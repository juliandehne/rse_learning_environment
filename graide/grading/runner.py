"""Create grading runs and execute them in a background thread."""

import logging
import threading
from decimal import Decimal

from django.conf import settings
from django.db import close_old_connections, connections, transaction
from django.utils import timezone

from . import llm, repository
from .models import CriterionResult, GradingRun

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
            CriterionResult(run=run, position=i, aspect=c.aspect, llm_prompt=c.llm_prompt, weight=c.weight)
            for i, c in enumerate(template.criteria.all())
        ])
    return run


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


def execute_run(run_id):
    run = GradingRun.objects.select_related("submission").get(pk=run_id)
    run.status, run.started = GradingRun.RUNNING, timezone.now()
    run.save(update_fields=["status", "started"])
    try:
        code, run.code_truncated = llm.truncate_code(run.submission.read_text())
        repo_evidence = ""
        run.repository_error = ""
        if run.use_repository:
            try:
                evidence = repository.build_evidence(run.repository_url)
                repo_evidence = evidence.text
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
        repository_only_without_evidence = run.submission.is_repository and not repo_evidence
        if not repository_only_without_evidence:
            for result in results:
                try:
                    kwargs = {"filename": run.submission.original_filename, "model": run.model_name}
                    if repo_evidence:
                        kwargs["repository_evidence"] = repo_evidence
                    grade = llm.grade_criterion(result.aspect, result.llm_prompt, code, **kwargs)
                    result.score, result.justification, result.raw_response = (
                        grade["score"], grade["justification"], grade.get("raw", ""))
                except llm.LLMError as exc:
                    result.error, result.raw_response = str(exc), exc.raw or ""
                except Exception as exc:  # noqa: BLE001 - one bad criterion must not kill the run
                    log.exception("Grading criterion %s failed", result.pk)
                    result.error = f"Unexpected error: {exc}"
                result.save(update_fields=["score", "justification", "raw_response", "error"])

        failed = [r for r in results if r.error]
        error_parts = []
        if repository_only_without_evidence:
            run.status = GradingRun.FAILED
            detail = run.repository_error or "no text files were found"
            error_parts.append(
                f"Repository evidence unavailable: {detail}; there is no uploaded file to grade.")
        elif results and len(failed) == len(results):
            run.status = GradingRun.FAILED
            error_parts.append("All criteria failed. First error: " + failed[0].error)
        else:
            run.status = GradingRun.DONE
            if failed:
                error_parts.append(
                    f"{len(failed)} of {len(results)} criteria failed; the total covers only the scored ones.")
        run.total_score = None if repository_only_without_evidence else weighted_total(results)
        if run.repository_error and not repository_only_without_evidence:
            error_parts.append(f"Repository evidence unavailable: {run.repository_error}; graded the uploaded file only.")
        run.error = " ".join(error_parts)
    except Exception as exc:  # noqa: BLE001 - e.g. the file vanished
        log.exception("Grading run %s failed", run_id)
        run.status, run.error = GradingRun.FAILED, f"Grading failed: {exc}"
    run.finished = timezone.now()
    run.save(update_fields=["status", "error", "code_truncated", "finished", "total_score",
                            "repository_commit", "repository_error", "repository_evidence",
                            "repository_files", "repository_truncated"])
    return run
