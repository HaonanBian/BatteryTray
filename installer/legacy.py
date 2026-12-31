"""Published Setup binaries used as uninstall.exe before the slim installer.

Only replace exact matches. Older, locally built and third-party uninstallers
must stay in place even if their file name and location happen to match.
"""

from pathlib import Path
import sys

from . import payload

# Byte length to SHA-256, from the GitHub release assets through v3.1.0.
LEGACY_SETUP = {
    23269099: "88a980818979bf424f09133592760d0f9ad9d3622ea9edef42ed3280a5a85248",  # 3.1.0
    23661117: "4efcd372ce4eb4eac27de47b4083f9a9725635b8bf7668719c4ab37cccac273e",  # 3.0.2
    23654501: "847f7a36c32124b50355af8229167e29961750bb2d2b7d382f83f3a43bd8e985",  # 3.0.1
    23649501: "6a36138c4d3ef2bf3863e07627e356ac662145e3e60301cf6f0f6b51f8449483",  # 3.0.0-beta.1
    23270600: "3b97096d3dc794a3817c29cf7d3558823ecc5381da2613d3e5a1f80d8a4af82a",  # 2.3.2
    23267094: "30007f334a5adec20ca368dfdcfe455500a95e9ff9fbaeb5dcf3683f4cc29097",  # 2.3.1
    21194187: "697ea7ed3bb404861582a73e3055613ed92e28f0e2e62c861ae3e04b56642d98",  # 2.3.0
    21192629: "3f6d5b40a1d75878c16320a9c8f326030b7ef4e33dd49447930aa9edd6f2fa1e",  # 2.2.0
    21189900: "149a573b83e28e281bfa716cef7c1ddaef664feecf5611159c1f6ea1fcbded97",  # 2.1.15
    21153531: "982bf7a22adcc259761e451cbc7a8a6bcdccee74ee3cef9cbe87f0c66fa1946e",  # 2.1.14
    21154926: "d6149ca166497e2b1cb81ecdb226ca96eccf2ce456df50120a765d9f8772db0b",  # 2.1.13
    20919907: "dc035d4244b7c11bb1538749793cec5b210f35bbf207b34aec62aa10fa0872df",  # 2.1.9
    20918746: "92b0f776c9cdcd3fa8e2937fe60e2f76db47264bedcc37a2a6d0301086f96a54",  # 2.1.8
    24726713: "ba643eefaa0d73b1107de0b71eda3b6eadf73e5cde02a449e68c439766d30c93",  # 2.1.6
    29441266: "d201e32b15a6b3803f8dace082e1262254371c4c344a109b9b3d9f600f1ea7a4",  # 2.1.5
    29398265: "e6d660d1e32edcdba418871b24f7e208ed9420a70a49d23967bd6f5d5a89d1f2",  # 2.1.4
    29395823: "eb140a03d25512df3ddb1418ff702b9dd9aa92e86921bf45b4c11c1a9b8f5620",  # 2.1.3
    29398597: "e110afc2c34a3b847fff7c8e9a072c8b3d882da4c87d08427ad9c55ef1fa3b3a",  # 2.1.2
    29396521: "2dfcaeba26ba0f09fab52d42001577994a33773dc4042dfca669c496b31ac8a9",  # 2.1.1
    29398401: "cdf76c988f01c8891e02ad98fbdc6c01c237e06cb8e1e656482a0a9b0c028411",  # 2.1.0
    29644521: "3db348828e71be638f6620ec28865cc1cfcd0eec770e049b83e7d4103872fa5a",  # 2.0.2
    29650527: "70341a7d76f02a3a3ce859fd39d15d78cb3c6a96a284e8b759f233db4ae64fb3",  # 2.0.1
    29679425: "5f028435c831eef7aa2c45e5e21ea881fef47e0cb6220e45b2416988149d0acb",  # 2.0.0
    29680638: "85111eae4c182e0ef8c390bf3ec52c74c39c24e01d9720dc98be4288f5e5b561",  # 1.3.6
    29675820: "be2e691013febb9401025504d9d197bff515c71deaf8d386c0d0d3e230fc007b",  # 1.3.5
    29673696: "14e075a7a5e6261e5a8898534f5367b30270493fdc01d617c6c2f944f1bcacd1",  # 1.3.4
    29667939: "01ac057f1cb1daf38d7df54d34a061e563c8439934631ade229d4228d2edbf97",  # 1.3.3
    29581878: "400297a7c4e0ff3d01cfda0e470d723a3d2bde5d8321ebaf2195577573765061",  # 1.3.2
    29578680: "f590098af2b1b2d2c13e22707cebc75a7f1d79a88b34375894e7b3165e3aab17",  # 1.3.1
    41811911: "58a840e10f255cd5f4af992299756561d864667f8eaed119a45de96882e9e182",  # 1.2.0
    29362086: "476c10ec9790c8351fd01543aa33c8e3b5bcb7bb49f32cdca2cb4592ae7297d7",  # 1.0.0
}


def migrate_uninstaller() -> bool:
    """Reclaim a redundant setup copy after an in-place EXE update."""
    if not getattr(sys, "frozen", False):
        return False
    exe = Path(sys.executable)
    folder = exe.parent
    target = folder / "uninstall.exe"
    try:
        if exe.name.lower() != "batterytray.exe" or not target.is_file():
            return False
        expected = LEGACY_SETUP.get(target.stat().st_size)
        if not expected or payload.registered_uninstaller() != target:
            return False
        # CPython 3.13 ships SHA-256 in the interpreter. Avoid adding
        # OpenSSL to the frozen tray just for this one-time comparison.
        from _sha2 import sha256
        digest = sha256()
        with target.open("rb") as stream:
            for chunk in iter(lambda: stream.read(128 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest() != expected:
            return False
        source = payload.uninstaller_source()
        if not 0 < source.stat().st_size <= 64 * 1024:
            return False
        with source.open("rb") as stream:
            if stream.read(2) != b"MZ":
                return False
        payload._copy_with_retry(source, target, attempts=1)
        return True
    except (OSError, ImportError, ValueError):
        # Read-only or busy installs can try again on the next start.
        return False
