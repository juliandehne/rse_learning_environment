"""Create grading runs and execute them in a background thread."""

import logging
import threading
from decimal import Decimal

from django.conf import settings
from django.db import close_old_connections, connections, transaction
from django.utils import timezone

from . import analysis, llm, repository
from .models import AnalysisLevel, CriterionResult, GradingRun

log = logging.getLogger(__name__)


def weighted_total(results):
    """sum(score * weight) / sum(weight) over results that have a score; None if there are none."""
    scored = [r for r in results if r.score is not None]
    weight = sum((Decimal(r.weight) for r in scored), Decimal(0))
    if not scored or weight <= 0:
        return None
    total = sum((Decimal(r.score) * Decimal(r.weight) for r in scored), Decimal(0)) / weight
    return total.quantize(Decimal("0.01"))


def create_run(submission, template, use_repository=False):
    """Snapshot the template's criteria into a pending run."""
    with transaction.atomic():
        run = GradingRun.objects.create(
            submission=submission, template_name=template.name, model_name=settings.OLLAMA_MODEL,
            use_repository=use_repository,
            repository_url=submission.assignment.repository_url if use_repository else "",
        )
        CriterionResult.objects.bulk_create([
            CriterionResult(run=run, position=i, aspect=c.aspect, llm_prompt=c.llm_prompt, weight=c.weight,
                            analysis_level=c.analysis_level)
            for i, c in enumerate(template.criteria.all())
        ])
    return run


def request_stop(run):
    """Ask a pending/running run to stop. The worker stops before the next criterion; the
    run is marked stopped right away so a run orphaned by a server restart can be stopped too."""
    if not run.is_active:
        return False
    GradingRun.objects.filter(pk=run.pk).update(cancel_requested=True, status=GradingRun.STOPPED,
                                                 finished=timezone.now(), error="Stopped by the user.")
    return True


def _stop_requested(run_id):
    return GradingRun.objects.filter(pk=run_id, cancel_requested=True).exists()


def start_run(run):
    """Execute the run inline (GRAIDE_GRADING_SYNC, tests) or in a daemon thread."""
    if settings.GRAIDE_GRADING_SYNC:
        execute_run(run.pk)
    else:
        threading.Thread(target=_thread_main, args=(run.pk,), name=f"grading-run-{run.pk}", daemon=True).start()


def _thread_main(run_id):
    close_old_connections()
    try:
        execute_run(run_id)
    finally:
        connections.close_all()  # the thread owns its own DB connection


RESULT_FIELDS = ["score", "justification", "raw_response", "error", "skipped"]


def _grade_one(result, run, repo, single_file, repository_evidence=""):
    """Grade one criterion along its analysis path. Returns True if any material was truncated."""
    level = result.analysis_level
    ok, reason = analysis.support(level)
    if not ok:
        result.skipped, result.error = True, reason
        return False
    if level == AnalysisLevel.REPOSITORY:
        backend = analysis.agent_backend()
        grade = backend(aspect=result.aspect, llm_prompt=result.llm_prompt, repo_path=repo.repo.path,
                        model=run.model_name)
        truncated = False
    else:
        if level == AnalysisLevel.SINGLE_FILE:
            material, label = single_file, run.submission.original_filename
        else:
            material, label = repo.material(level), repo.repo.name
        material, truncated = analysis.truncate(material)
        kwargs = {"filename": label, "model": run.model_name, "level": level}
        if repository_evidence:
            kwargs["repository_evidence"] = repository_evidence
        grade = llm.grade_criterion(result.aspect, result.llm_prompt, material, **kwargs)
    result.score, result.justification, result.raw_response = (
        grade["score"], grade["justification"], grade.get("raw", ""))
    return truncated


def execute_run(run_id):
    run = GradingRun.objects.select_related("submission__assignment").get(pk=run_id)
    if run.cancel_requested:
        return run
    run.status, run.started = GradingRun.RUNNING, timezone.now()
    run.save(update_fields=["status", "started"])
    repo = analysis.RepositoryContext(run.submission.assignment.repository_url)
    stopped = False
    try:
        if _stop_requested(run_id):
            stopped = True
        code, run.code_truncated = llm.truncate_code(run.submission.read_text())
        repository_evidence = ""
        run.repository_error = ""
        if run.use_repository and not stopped:
            try:
                evidence = repository.build_evidence(run.repository_url)
                repository_evidence = evidence.text
                run.repository_commit = evidence.commit
                run.repository_evidence = evidence.text
                run.repository_files = list(evidence.files)
                run.repository_truncated = evidence.truncated
            except repository.RepositoryError as exc:
                run.repository_error = str(exc)
            except Exception as exc:
                log.exception("Repository evidence failed for run %s", run_id)
                run.repository_error = f"Unexpected repository error: {exc}"

        results = list(run.results.all())
        repository_only_without_evidence = run.submission.is_repository and not repository_evidence
        if not stopped and not repository_only_without_evidence:
            for result in results:
                if _stop_requested(run_id):
                    stopped = True
                if stopped:
                    result.skipped, result.error = True, "Not graded: the run was stopped."
                    result.save(update_fields=RESULT_FIELDS)
                    continue
                try:
                    run.code_truncated |= _grade_one(result, run, repo, code, repository_evidence)
                except llm.LLMError as exc:
                    result.error, result.raw_response = str(exc), exc.raw or ""
                except (analysis.RepositoryError, repository.RepositoryError) as exc:
                    result.error = str(exc)
                except Exception as exc:  # noqa: BLE001 - one bad criterion must not kill the run
                    log.exception("Grading criterion %s failed", result.pk)
                    result.error = f"Unexpected error: {exc}"
                result.save(update_fields=RESULT_FIELDS)

        graded = [r for r in results if not r.skipped]
        failed = [r for r in graded if r.error]
        skipped = len(results) - len(graded)
        notes = []

        if repository_only_without_evidence:
            detail = run.repository_error or "no text files were found"
            notes.append(f"Repository evidence unavailable: {detail}; there is no uploaded file to grade.")
            run.status = GradingRun.FAILED
            run.total_score = None
        else:
            run.total_score = weighted_total(results)
            if stopped:
                run.status = GradingRun.STOPPED
                notes.append("Stopped by the user; the total covers only the scored criteria.")
            elif graded and len(failed) == len(graded):
                run.status = GradingRun.FAILED
                notes.append("All gradable criteria failed. First error: " + failed[0].error)
            elif not graded:
                run.status = GradingRun.FAILED
                notes.append("No criterion could be graded with the configured capabilities.")
            else:
                run.status = GradingRun.DONE
            if failed and not (graded and len(failed) == len(graded)):
                notes.append(f"{len(failed)} of {len(graded)} graded criteria failed")
            if skipped:
                notes.append(f"{skipped} skipped (analysis level not available or run stopped)")
            if run.repository_error:
                notes.append(f"Repository evidence unavailable: {run.repository_error}; graded the uploaded file only.")
        run.error = "; ".join(notes)
    except Exception as exc:  # noqa: BLE001 - e.g. the file vanished
        log.exception("Grading run %s failed", run_id)
        run.status, run.error = GradingRun.FAILED, f"Grading failed: {exc}"
    finally:
        try:
            repo.cleanup()
        except Exception:  # noqa: BLE001 - temp dir cleanup is best effort
            log.warning("Could not remove the clone for run %s", run_id)
    run.finished = timezone.now()
    run.save(update_fields=["status", "error", "code_truncated", "finished", "total_score",
                            "repository_commit", "repository_error", "repository_evidence",
                            "repository_files", "repository_truncated"])
    return run
