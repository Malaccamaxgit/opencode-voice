import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "eval_fleurs.py"
_spec = importlib.util.spec_from_file_location("eval_fleurs", SCRIPT)
eval_fleurs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(eval_fleurs)


def test_word_error_distance_handles_substitution_insertion_and_deletion():
    assert eval_fleurs.words("Hello, WORLD!") == ["hello", "world"]
    assert eval_fleurs.edit_distance(["a", "b"], ["a", "b"]) == 0
    assert eval_fleurs.edit_distance(["a", "b"], ["a", "c"]) == 1
    assert eval_fleurs.edit_distance(["a"], ["a", "b"]) == 1
    assert eval_fleurs.edit_distance(["a", "b"], ["a"]) == 1
