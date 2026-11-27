"""Create grading runs and execute them in a background thread."""

import logging
import threading
from decimal import Decimal

from django.conf import settings
from django.db import close_old_connections, connections, transaction
from django.utils import timezone

from . import analysis, llm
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


def create_run(submission, template):
    """Snapshot the template's criteria into a pending run."""
    with transaction.atomic():
        run = GradingRun.objects.create(submission=submission, template_name=template.name,
                                        model_name=settings.OLLAMA_MODEL)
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


def _grade_one(result, run, repo, single_file):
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
        grade = llm.grade_criterion(result.aspect, result.llm_prompt, material, filename=label,
                                    model=run.model_name, level=level)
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
        results = list(run.results.all())
        single_file = None
        if any(r.analysis_level == AnalysisLevel.SINGLE_FILE for r in results):
            single_file = run.submission.read_text()
        for result in results:
            if _stop_requested(run_id):
                stopped = True
            if stopped:
                result.skipped, result.error = True, "Not graded: the run was stopped."
                result.save(update_fields=RESULT_FIELDS)
                continue
            try:
                run.code_truncated |= _grade_one(result, run, repo, single_file)
            except llm.LLMError as exc:
                result.error, result.raw_response = str(exc), exc.raw or ""
            except analysis.RepositoryError as exc:
                result.error = str(exc)
            except Exception as exc:  # noqa: BLE001 - one bad criterion must not kill the run
                log.exception("Grading criterion %s failed", result.pk)
                result.error = f"Unexpected error: {exc}"
            result.save(update_fields=RESULT_FIELDS)

        run.total_score = weighted_total(results)
        graded = [r for r in results if not r.skipped]
        failed = [r for r in graded if r.error]
        skipped = len(results) - len(graded)
        if stopped or _stop_requested(run_id):
            run.status, run.error = GradingRun.STOPPED, "Stopped by the user; the total covers only the scored criteria."
        elif graded and len(failed) == len(graded):
            run.status = GradingRun.FAILED
            run.error = "All gradable criteria failed. First error: " + failed[0].error
        elif not graded:
            run.status = GradingRun.FAILED
            run.error = "No criterion could be graded with the configured capabilities."
        else:
            run.status = GradingRun.DONE
            notes = []
            if failed:
                notes.append(f"{len(failed)} of {len(graded)} graded criteria failed")
            if skipped:
                notes.append(f"{skipped} skipped (analysis level not available)")
            if notes:
                run.error = "; ".join(notes) + "; the total covers only the scored ones."
    except Exception as exc:  # noqa: BLE001 - e.g. the file vanished
        log.exception("Grading run %s failed", run_id)
        run.status, run.error = GradingRun.FAILED, f"Grading failed: {exc}"
    finally:
        try:
            repo.cleanup()
        except Exception:  # noqa: BLE001 - temp dir cleanup is best effort
            log.warning("Could not remove the clone for run %s", run_id)
    run.finished = timezone.now()
    run.save(update_fields=["status", "error", "code_truncated", "finished", "total_score"])
    return run
