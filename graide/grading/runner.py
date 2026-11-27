"""Create grading runs and execute them in a background thread."""

import logging
import threading
from decimal import Decimal

from django.conf import settings
from django.db import close_old_connections, connections, transaction
from django.utils import timezone

from . import llm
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


def create_run(submission, template):
    """Snapshot the template's criteria into a pending run."""
    with transaction.atomic():
        run = GradingRun.objects.create(submission=submission, template_name=template.name,
                                        model_name=settings.OLLAMA_MODEL)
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
        results = list(run.results.all())
        for result in results:
            try:
                grade = llm.grade_criterion(result.aspect, result.llm_prompt, code,
                                            filename=run.submission.original_filename, model=run.model_name)
                result.score, result.justification, result.raw_response = (
                    grade["score"], grade["justification"], grade.get("raw", ""))
            except llm.LLMError as exc:
                result.error, result.raw_response = str(exc), exc.raw or ""
            except Exception as exc:  # noqa: BLE001 - one bad criterion must not kill the run
                log.exception("Grading criterion %s failed", result.pk)
                result.error = f"Unexpected error: {exc}"
            result.save(update_fields=["score", "justification", "raw_response", "error"])

        run.total_score = weighted_total(results)
        failed = [r for r in results if r.error]
        if results and len(failed) == len(results):
            run.status = GradingRun.FAILED
            run.error = "All criteria failed. First error: " + failed[0].error
        else:
            run.status = GradingRun.DONE
            if failed:
                run.error = f"{len(failed)} of {len(results)} criteria failed; the total covers only the scored ones."
    except Exception as exc:  # noqa: BLE001 - e.g. the file vanished
        log.exception("Grading run %s failed", run_id)
        run.status, run.error = GradingRun.FAILED, f"Grading failed: {exc}"
    run.finished = timezone.now()
    run.save(update_fields=["status", "error", "code_truncated", "finished", "total_score"])
    return run
