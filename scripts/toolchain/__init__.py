"""Build and verify native Elisa toolchain bundles.

`verified_download` fetches archives whose SHA-256 is known in advance,
`provision` supplies LLVM, Go and Z3 to a fresh Linux host, and `source_build`
builds the Stage0 compiler, seeds Stage1 and builds elisapkg from pinned
source revisions.
"""
