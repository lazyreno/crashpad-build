"""Exercise the staged handler over a real pipe on a native macOS runner."""
import os
import struct
import subprocess
import tempfile
import unittest

from sdk_variant import sandbox_hashes


class PublicSdkTest(unittest.TestCase):
    def test_rejects_private_symbols(self):
        for path, data in (("bin/crashpad_handler.dSYM/Contents/Info.plist", b"plist"),
                           ("lib/obj/client/libclient.a", b"__debug_info\0__DWARF\0"),
                           ("bin/crashpad_handler", b"__DWARF\0")):
            with self.subTest(path=path), self.assertRaises(ValueError):
                sandbox_hashes([path], lambda _: data)


@unittest.skipUnless(os.getenv("SANDBOX_HANDLER"), "requires built sandbox handler")
class SandboxHandlerTest(unittest.TestCase):
    def handshake(self, *groups):
        with tempfile.TemporaryDirectory() as db:
            read_fd, write_fd = os.pipe()
            with os.fdopen(read_fd, "rb") as reader, os.fdopen(write_fd, "wb") as writer:
                with subprocess.Popen([os.environ["SANDBOX_HANDLER"], "--database=" + db,
                                       "--handshake-fd=" + str(write_fd),
                                       *("--handshake-app-group=" + group for group in groups)],
                                      pass_fds=(write_fd,), stderr=subprocess.PIPE) as child:
                    writer.close()
                    # No check-in. Closing our reader lets a registered server exit.
                    import select
                    self.assertTrue(select.select([reader], [], [], 8)[0])
                    header = reader.read(12)
                    name = reader.read(struct.unpack("=I", header[8:])[0]) if len(header) == 12 else b""
                    reader.close()
                    _, diagnostic = child.communicate(timeout=8)
                    self.assertGreater(child.returncode, 0, diagnostic)
                    return name

    def test_reject_invalid_app_group(self):
        for values in ((), ("",), ("test.a", "test.a"), (".a",), ("test..a",),
                       ("test.a/",), ("test.\n",), ("test." + "a"*64,)):
            with self.subTest(values=values):
                self.assertEqual(self.handshake(*values), b"")

    def test_scoped_handshake_is_unique(self):
        group = "test." + "a"*63
        first = self.handshake(group)
        self.assertTrue(first.startswith(group.encode() + b".handshake."), first)
        self.assertLess(len(first), 128)
        self.assertNotEqual(first, self.handshake(group))

if __name__ == "__main__":
    unittest.main()
