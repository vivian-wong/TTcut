import importlib.util
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
HAS_TORCH = importlib.util.find_spec("torch") is not None
HAS_MODELS = (ROOT / "models" / "blurball_best.pt").is_file()


@unittest.skipUnless(HAS_TORCH and HAS_MODELS, "requires PyTorch and blurball_best.pt")
class ModelContractTests(unittest.TestCase):
    def test_cpu_checkpoint_shapes(self):
        import torch

        from ttcut_worker.blurball_models import load_blurball

        ball = load_blurball(ROOT / "models" / "blurball_best.pt", "cpu")
        with torch.inference_mode():
            ball_output = ball.model(torch.zeros((1, 9, 288, 512)))[0]
        self.assertEqual(tuple(ball_output.shape[:2]), (1, 3))


if __name__ == "__main__":
    unittest.main()
