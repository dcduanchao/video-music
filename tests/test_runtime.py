import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app
import setup_runtime


class RuntimeTests(unittest.TestCase):
    def test_index_selection(self):
        for driver, capability, expected in [
            ("CUDA UMD Version: 13.5", "8.6", "cu132"),
            ("CUDA Version: 13.1", "8.6", "cu130"),
            ("CUDA Version: 13.1", "6.1", "cu128"),
            ("CUDA Version: 12.7", "8.6", "cu126"),
        ]:
            with self.subTest(driver=driver, capability=capability), \
                 patch.dict("os.environ", CUDA_VISIBLE_DEVICES="0"), \
                 patch.object(subprocess, "check_output", side_effect=[driver, capability]):
                self.assertEqual(setup_runtime.cuda_index(), expected)

    def test_model_specific_fallback(self):
        info = {"torch_cuda": False, "onnx_cuda": True}
        for model in app.MODELS:
            self.assertEqual(app.resolve_device(info, "gpu", model), "cpu")
        info = {"torch_cuda": True, "onnx_cuda": False}
        self.assertEqual(app.resolve_device(info, "auto", "mdx"), "cpu")
        self.assertEqual(app.resolve_device(info, "auto", "roformer"), "gpu")
        self.assertEqual(app.resolve_device(info, "cpu", "roformer"), "cpu")

    @patch.object(setup_runtime, "cuda_index", return_value="cu132")
    @patch.object(setup_runtime, "installed", side_effect=lambda name: None if name == "onnxruntime" else "1")
    @patch.object(subprocess, "run")
    @patch.object(setup_runtime, "install")
    def test_repair_and_recheck(self, install, *_):
        with patch.object(setup_runtime, "probe", side_effect=[1, 0]) as probe:
            setup_runtime.setup()
            self.assertEqual(probe.call_count, 2)
            self.assertIn("https://download.pytorch.org/whl/cu132", install.call_args.args)
        install.reset_mock()
        with patch.object(setup_runtime, "probe", return_value=0):
            setup_runtime.setup()
            install.assert_not_called()

    def test_only_report_current_separation(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            log = path / "worker.log"
            log.write_bytes(b"100%|###| 60/60 [00:10<00:00]")
            app.write_status(path, stage="separating", state="running", log_start=log.stat().st_size)
            self.assertNotIn("total", app.job_status(path))
            with log.open("ab") as stream:
                stream.write(b"\r  0%|   | 0/3 [00:00<?, ?it/s]\r 33%|#  | 1/3 [00:01<00:02]")
            status = app.job_status(path)
            self.assertEqual((status["completed"], status["total"]), (1, 3))
            app.write_status(path, state="done", stage="done")
            self.assertNotIn("total", app.job_status(path))
