import unittest
from pathlib import Path
import tempfile, subprocess, shutil, sys

class HookTests(unittest.TestCase):
 def test_installer_narrow_and_idempotent(self):
    with tempfile.TemporaryDirectory() as tmp:
      root=Path(tmp)
      (root/'v061_prospective.py').write_text('def a():\n    payload = attach_hybrid_nonblocking(payload)\n')
      (root/'stage295_p27').mkdir(); (root/'stage295_p27'/'shadow.py').write_text('')
      script=Path(__file__).resolve().parents[1]/'install_p27.py'
      a=subprocess.run([sys.executable,str(script)],cwd=root,capture_output=True,text=True)
      self.assertEqual(a.returncode,0,a.stderr+a.stdout)
      self.assertIn('attach_challenger_v2_nonblocking', (root/'v061_prospective.py').read_text())
      b=subprocess.run([sys.executable,str(script)],cwd=root,capture_output=True,text=True)
      self.assertEqual(b.returncode,0,b.stderr+b.stdout)
      self.assertEqual((root/'v061_prospective.py').read_text().count('attach_challenger_v2_nonblocking(payload, db_client)'),1)
 def test_installer_rejects_unexpected_source(self):
    with tempfile.TemporaryDirectory() as tmp:
      root=Path(tmp)
      (root/'v061_prospective.py').write_text('no anchor')
      (root/'stage295_p27').mkdir();(root/'stage295_p27'/'shadow.py').write_text('')
      script=Path(__file__).resolve().parents[1]/'install_p27.py'
      p=subprocess.run([sys.executable,str(script)],cwd=root,capture_output=True,text=True)
      self.assertNotEqual(p.returncode,0)
      self.assertEqual((root/'v061_prospective.py').read_text(),'no anchor')
