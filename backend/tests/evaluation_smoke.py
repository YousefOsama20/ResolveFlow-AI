"""Replay the official retail evaluator offline and verify its database-state reward."""

import argparse
from pathlib import Path

from scripts.download_datasets import write_json
from scripts.prepare_evaluation import initialize_scenario, load_tasks, score


def verify_outcomes(workspace: Path) -> None:
    """Compare the official database rewards for two offline replays.

    Replay an empty trajectory and one that applies the expected return.
    Remove the temporary transcript and write the comparison to offline-results.json.

    Args:
        workspace: Private directory for the temporary transcript and result report.

    Raises:
        AssertionError: If the expected action fails, scenario resets differ,
            or the evaluator returns unexpected rewards.
        OSError: If evaluator inputs or outputs cannot be read or written.
    """
    task = next(task for task in load_tasks("test") if task["id"] == "5")
    baseline = initialize_scenario(task)
    from tau2.data_model.message import AssistantMessage, ToolCall
    from tau2.data_model.simulation import SimulationRun

    original_hash = baseline.get_db_hash()
    action = next(action for action in task["evaluation_criteria"]["actions"] if action["name"] == "return_delivered_order_items")
    call = ToolCall(id="offline-replay-1", name=action["name"], arguments=action["arguments"])
    response = baseline.get_response(call)
    assert not response.error
    assert baseline.get_db_hash() != original_hash
    assert initialize_scenario(task).get_db_hash() == original_hash

    workspace.mkdir(parents=True, exist_ok=True)
    simulation_path = workspace / "offline-transcript.json"
    results = {}
    try:
        trajectories = {
            "no_action": [],
            # A write-only trace deliberately omits the official read tool calls.
            "expected_state": [AssistantMessage.text("", tool_calls=[call]), response],
        }
        for name, messages in trajectories.items():
            simulation = SimulationRun(
                id=name, task_id=task["id"], start_time="", end_time="",
                duration=0, termination_reason="agent_stop", messages=messages,
            )
            simulation_path.write_text(simulation.model_dump_json(), encoding="utf-8")
            evaluation = score(task, simulation_path, {"scorer": "substring"}, "env")
            results[name] = evaluation["result"]["db_check"]["db_reward"]
    finally:
        simulation_path.unlink(missing_ok=True)
    assert results == {"no_action": 0.0, "expected_state": 1.0}, results
    write_json(workspace / "offline-results.json", results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("workspace", type=Path)
    verify_outcomes(parser.parse_args().workspace)
