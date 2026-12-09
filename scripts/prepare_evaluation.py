"""Prepare private retail benchmark inputs and replay transcripts with the official evaluator."""

import argparse
import json
import os
from copy import deepcopy
from pathlib import Path
from typing import TYPE_CHECKING, Any

from scripts.download_datasets import RAW, TAU, verify, write_json
from scripts.validate_data import unique_object

if TYPE_CHECKING:
    from tau2.environment.environment import Environment

RETAIL = RAW / "tau2_retail"
PRIVATE = RAW.parent / "evaluation"


def load_tasks(split: str) -> list[dict[str, Any]]:
    """Read tasks belonging to an official retail benchmark split.

    Args:
        split: Name from the pinned split file, such as train, test, or base.

    Returns:
        Selected task records in their source order.

    Raises:
        ValueError: If source integrity fails, IDs are invalid or duplicated,
            train and test overlap, or the requested split is absent.
        OSError: If the benchmark files cannot be read.
    """
    verify("tau2_retail")
    tasks = json.loads((RETAIL / "tasks.json").read_bytes(), object_pairs_hook=unique_object)
    splits = json.loads((RETAIL / "split_tasks.json").read_bytes(), object_pairs_hook=unique_object)
    by_id = {task["id"]: task for task in tasks}
    if len(by_id) != len(tasks):
        raise ValueError("Duplicate benchmark task IDs")
    for name, ids in splits.items():
        if len(ids) != len(set(ids)) or not set(ids) <= by_id.keys():
            raise ValueError(f"Invalid benchmark split: {name}")
    if set(splits["train"]) & set(splits["test"]):
        raise ValueError("Official train and test IDs overlap")
    if split not in splits:
        raise ValueError(f"Unknown official split {split!r}")
    ids = set(splits[split])
    return [task for task in tasks if task["id"] in ids]


class Baseline:
    """Keep a verified retail database snapshot for independent evaluator runs."""

    def __init__(self) -> None:
        """Verify the pinned retail inputs and retain the database snapshot as bytes."""
        verify("tau2_retail")
        self._source = (RETAIL / "db.json").read_bytes()

    def reset(self) -> dict[str, Any]:
        """Parse a fresh retail database from the stored snapshot."""
        return json.loads(self._source, object_pairs_hook=unique_object)


def prepare() -> None:
    """Validate the official splits and write counts and baseline details to the private manifest."""
    write_json(PRIVATE / "manifest.json", {
        "source_revision": TAU, "splits": {name: len(load_tasks(name)) for name in ("train", "test", "base")},
        "baseline": str(RETAIL / "db.json"),
        "visibility": "Evaluator process only",
    })


def configure_upstream() -> None:
    # Upstream locates assets beneath TAU2_DATA_DIR. Only retail assets are needed here.
    """Prepare local retail assets for the installed benchmark package.

    Copy missing inputs, verify every staged asset, and configure the process
    environment for data lookup, logging, and LiteLLM's local cost map.

    Raises:
        ValueError: If a local evaluator asset differs from the pinned source.
        OSError: If assets cannot be copied or read.
    """
    import shutil

    from scripts.download_datasets import digest

    data = PRIVATE / "upstream_data"
    target = data / "tau2" / "domains" / "retail"
    target.mkdir(parents=True, exist_ok=True)
    for name in ("db.json", "policy.md", "tasks.json", "split_tasks.json"):
        if not (target / name).exists():
            shutil.copyfile(RETAIL / name, target / name)
        if digest(target / name) != digest(RETAIL / name):
            raise ValueError(f"Evaluator input differs from pinned benchmark: {name}")
    os.environ["TAU2_DATA_DIR"] = str(data)
    os.environ.setdefault("LOGURU_LEVEL", "WARNING")
    os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")


def initialize_scenario(task_row: dict[str, Any]) -> "Environment":
    """Initialize a fresh official retail scenario for a task.

    Configure the upstream data path, load the baseline and policy, and apply
    initialization data, actions, and message history when present.

    Args:
        task_row: Pinned task record, optionally containing initial state.

    Returns:
        An upstream retail environment with the task's state applied.

    Raises:
        ValidationError: If the task or retail baseline fails upstream validation.
        ValueError: If evaluator assets fail verification.
        ImportError: If the upstream evaluator is unavailable.
    """
    configure_upstream()
    from tau2.data_model.tasks import Task
    from tau2.domains.retail.data_model import RetailDB
    from tau2.domains.retail.environment import get_environment

    task = Task.model_validate(deepcopy(task_row))
    db = RetailDB.model_validate(Baseline().reset())
    environment = get_environment(db=db, policy=(RETAIL / "policy.md").read_text(encoding="utf-8"))
    state = task.initial_state
    if state is not None:
        environment.set_state(
            initialization_data=state.initialization_data,
            initialization_actions=state.initialization_actions,
            message_history=state.message_history or [],
        )
    return environment


def score(
    task_row: dict[str, Any], simulation_path: Path,
    communication_config: dict[str, Any], evaluation_type: str = 'all',
) -> dict[str, Any]:
    """Score a saved half-duplex transcript with the official retail evaluator.

    Stage the evaluator assets and pass the requested mode and communication
    configuration to the upstream evaluator. Full scoring can invoke the configured
    communication scorer.

    Args:
        task_row: Pinned task record corresponding to the transcript.
        simulation_path: Path to the upstream SimulationRun JSON file.
        communication_config: Fields accepted by the upstream communication scorer.
        evaluation_type: Upstream evaluation mode, such as all or env.

    Returns:
        The benchmark revision, task and simulation IDs, mode, and serialized reward.

    Raises:
        ValidationError: If the task, transcript, or scoring config is invalid.
        ValueError: If the mode or transcript does not match the evaluation requirements.
        OSError: If evaluator files cannot be read.
    """
    configure_upstream()
    from tau2.data_model.simulation import SimulationRun
    from tau2.data_model.tasks import Task
    from tau2.evaluator.evaluator import (
        CommunicateScoring,
        EvaluationType,
        evaluate_simulation,
    )

    simulation = SimulationRun.model_validate_json(simulation_path.read_bytes())
    task = Task.model_validate(task_row)
    if simulation.task_id != task.id or simulation.messages is None:
        raise ValueError("Expected a half-duplex transcript for the selected task")
    reward = evaluate_simulation(
        simulation, task, EvaluationType(evaluation_type), solo_mode=False, domain="retail",
        communicate_scoring=CommunicateScoring.model_validate(communication_config),
    )
    return {"source_revision": TAU, "task_id": task.id, "simulation_id": simulation.id,
            "evaluation_type": evaluation_type, "result": reward.model_dump(mode="json")}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", default="test", choices=("test", "train", "base"))
    parser.add_argument("--task-id")
    parser.add_argument("--simulation", type=Path)
    parser.add_argument("--communication-config", type=Path)
    parser.add_argument("--evaluation-type", choices=("all", "env"), default="all")
    args = parser.parse_args()
    prepare()
    if args.task_id:
        task = next((row for row in load_tasks(args.split) if row["id"] == args.task_id), None)
        if task is None:
            parser.error("Task ID is absent from the selected split")
        initialize_scenario(task)
        if args.simulation:
            if args.evaluation_type == "all" and not args.communication_config:
                parser.error("--communication-config is required for full scoring")
            configuration = (json.loads(args.communication_config.read_bytes())
                             if args.communication_config else {"scorer": "substring"})
            write_json(PRIVATE / "result.json", score(task, args.simulation, configuration, args.evaluation_type))
