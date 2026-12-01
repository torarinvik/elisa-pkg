"""Build and verify native Elisa toolchain bundles.

`verified_download` fetches archives whose SHA-256 is known in advance, `llvm`
chooses and installs the LLVM to build against, `provision` supplies LLVM, Go
and Z3 to a Linux host, `stage0_revision` picks the Stage0 commit from build
records, and `source_build` builds Stage0, seeds Stage1 and builds elisapkg
from pinned source revisions.
"""
