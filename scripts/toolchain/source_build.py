"""Build the Elisa compiler and elisapkg from pinned source revisions.

Each step runs the projects' own recipe: Elisa-core's receipt-producing Stage0
build, the compiler's Stage1 seed and snapshot scripts, and this repository's
scripts/build.sh. The two compiler rebuilds run under
scripts/compiler_rebuild_timeout.py, as in CI, instead of the compilers' own
five-second limits, which only warm caches meet. A step reuses the product of
an earlier run while that product's provenance check still passes, so an
interrupted bootstrap resumes where it stopped.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
import resource
import shutil
import subprocess

from toolchain.provision import HostTools

FULL_REVISION = re.compile(r"[0-9a-f]{40}")
# Stage0 exits with this status after saving a partial analysis; rerunning resumes it.
ANALYSIS_CHECKPOINT_STATUS = "75"
STAGE0_LIMIT_SECONDS = "1800"
SEED_LIMIT_SECONDS = "14400"
# With at least this much memory, Stage0 analyses the whole compiler in one
# process. Below it, Stage0 analyses in resumable steps, which use less memory
# and take much longer.
SINGLE_PASS_SEED_MEMORY_GIB = 48


def default_seed_memory_gib() -> int:
    """The single-pass seed limit, or three quarters of this host's memory if that is less."""
    physical_gib = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") // 1024 ** 3
    return max(1, min(SINGLE_PASS_SEED_MEMORY_GIB, physical_gib * 3 // 4))


@dataclass(frozen=True)
class SourceRevision:
    """A git repository, as a path or URL, and the full commit hash to build from it."""

    repository: str
    revision: str

    def __post_init__(self) -> None:
        if not FULL_REVISION.fullmatch(self.revision):
            raise ValueError(f"revision must be a full 40-digit commit hash: {self.revision}")


@dataclass(frozen=True)
class BootstrapPlan:
    """What a source bootstrap builds, and where it keeps its sources and products."""

    compiler: SourceRevision
    stage0: SourceRevision
    work: Path
    package_manager_root: Path
    seed_memory_gib: int

    @property
    def rebuild_supervisor(self) -> list[str]:
        return ["python3", str(self.package_manager_root / "scripts/compiler_rebuild_timeout.py")]


def build_toolchain(plan: BootstrapPlan, tools: HostTools) -> tuple[Path, Path]:
    """Build Stage0, seed and snapshot Stage1, and build elisapkg.

    Return the compiler snapshot directory and the elisapkg executable, which
    `install-toolchain.py pack` turns into a bundle.
    """
    sources = plan.work / "src"
    stage0_root = checkout(plan.stage0, sources / f"Elisa-core-{plan.stage0.revision[:12]}")
    compiler_root = checkout(plan.compiler, sources / f"Elisa-compiler-{plan.compiler.revision[:12]}")
    environment = build_environment(tools, plan.work)
    stage0 = build_stage0(stage0_root / "compiler", environment, plan.rebuild_supervisor)
    seed_stage1(compiler_root, stage0_root, stage0, environment, plan)
    snapshot = install_snapshot(compiler_root, plan.work / "compiler-install", environment)
    return snapshot, build_package_manager(plan.package_manager_root, snapshot, environment)


def checkout(source: SourceRevision, destination: Path) -> Path:
    """Check out exactly `source.revision` into `destination` as a shallow git repository.

    The Stage1 seed reads its source revision from git, so an exported tree
    without `.git` cannot be seeded. A clean checkout of the same commit is reused.
    """
    if (destination / ".git").is_dir() and git_output(destination, "rev-parse", "HEAD") == source.revision \
            and git_output(destination, "status", "--porcelain", "--untracked-files=no") == "":
        return destination
    partial = destination.with_name(destination.name + ".part")
    shutil.rmtree(partial, ignore_errors=True)
    partial.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", str(partial)], check=True)
    subprocess.run(["git", "-C", str(partial), "fetch", "-q", "--depth", "1", "--no-tags",
                    source.repository, source.revision], check=True)
    subprocess.run(["git", "-C", str(partial), "checkout", "-q", "--detach", "FETCH_HEAD"], check=True)
    if git_output(partial, "rev-parse", "HEAD") != source.revision:
        raise ValueError(f"{source.repository} did not check out {source.revision}")
    shutil.rmtree(destination, ignore_errors=True)
    partial.rename(destination)
    return destination


def git_output(repository: Path, *arguments: str) -> str:
    result = subprocess.run(["git", "-C", str(repository), *arguments],
                            capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else ""


def build_environment(tools: HostTools, work: Path) -> dict[str, str]:
    """A clean environment that selects the provisioned tools for every build step."""
    cache = work / "cache"
    temporary = work / "tmp"
    temporary.mkdir(parents=True, exist_ok=True)
    search_path = (tools.z3.parent, tools.go.parent, tools.llvm_bin,
                   "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin")
    clang = tools.llvm_bin / "clang"
    # The Stage1 receipt records the link command clang derives from LIBRARY_PATH,
    # and the installed compiler refuses to run when its caller's differs.
    caller = {name: os.environ[name] for name in ("LIBRARY_PATH",) if name in os.environ}
    return {
        **caller,
        "HOME": os.environ.get("HOME", str(work)),
        "LANG": "C.UTF-8",
        "PATH": os.pathsep.join(dict.fromkeys(str(entry) for entry in search_path)),
        "TMPDIR": str(temporary),
        "GOCACHE": str(cache / "go-build"),
        "GOPATH": str(cache / "gopath"),
        "XDG_CACHE_HOME": str(cache),
        "LLVM_CONFIG": str(tools.llvm_config),
        "ELISA_LLVM_BIN_DIR": str(tools.llvm_bin),
        "ELISA_CLANG": str(clang),
        # Stage0's cgo flags include the clang-only -gline-tables-only. Its receipt
        # records CC and CXX and the seed's Stage0 check compares them, so every
        # step uses the same pair.
        "CC": str(clang),
        "CXX": str(tools.llvm_bin / "clang++"),
    }


def build_stage0(root: Path, environment: dict[str, str], supervisor: list[str]) -> Path:
    """Build Stage0 with Elisa-core's receipt recipe and return the compiler binary.

    This is the command Elisa-core's `make build` runs. Make would clear CC and
    CXX, and Linux needs them: its default g++ rejects Stage0's cgo flags.
    """
    binary = root / "bin" / "elisac"
    provenance = ["python3", "scripts/stage0_provenance.py"]
    target = ["--root", ".", "--binary", "bin/elisac"]
    if binary.is_file() and subprocess.run(provenance + ["check", *target], cwd=root, env=environment,
                                           capture_output=True).returncode == 0:
        return binary
    binary.parent.mkdir(exist_ok=True)
    subprocess.run(supervisor + ["--limit-seconds", STAGE0_LIMIT_SECONDS, "--",
                                 *provenance, "build", *target],
                   cwd=root, check=True, env=dict(environment, ELISA_REBUILD_SUPERVISED="1"))
    return binary


def seed_stage1(compiler_root: Path, stage0_root: Path, stage0: Path,
                environment: dict[str, str], plan: BootstrapPlan) -> None:
    """Seed `bin/elisac-stage1` and the runtime object with the compiler's own seed script."""
    product = compiler_root / "bin" / "elisac-stage1"
    seed_environment = dict(
        environment,
        REPO_ROOT=str(compiler_root),
        ELISA_CORE=str(stage0_root),
        ELISACORE_BIN=str(stage0),
        ELISA_STAGE1_BIN=str(product),
        ELISA_RUNTIME_OBJ=str(compiler_root / "build/runtime/elisacore_runtime.o"),
        ELISA_STAGE1_SEED_OPT_LEVEL="-O3",
        ELISA_STAGE1_SEED_MAX_RSS_KB=str(plan.seed_memory_gib * 1024 * 1024),
        TMPDIR=str(compiler_root / "build/tmp"),
    )
    if plan.seed_memory_gib >= SINGLE_PASS_SEED_MEMORY_GIB:
        seed_environment["ELISACORE_ANALYSIS_BOOTSTRAP"] = "0"
    if product.is_file() and subprocess.run(
            ["bash", "scripts/assert_stage1_fresh.sh", str(product)], cwd=compiler_root,
            env=seed_environment, capture_output=True).returncode == 0:
        return
    for directory in ("bin", "build/runtime", "build/tmp"):
        (compiler_root / directory).mkdir(parents=True, exist_ok=True)
    subprocess.run(plan.rebuild_supervisor + [
        "--limit-seconds", SEED_LIMIT_SECONDS, "--resume-status", ANALYSIS_CHECKPOINT_STATUS,
        "--", "bash", "scripts/elisac_stage1.sh", "--seed",
    ], cwd=compiler_root, env=seed_environment, check=True, preexec_fn=raise_stack_limit)


def raise_stack_limit() -> None:
    """Allow the largest main-thread stack: Linux links Stage1 without a stack-size flag.

    macOS refuses a soft limit as high as its unlimited hard limit, and keeps its own.
    """
    _, hard = resource.getrlimit(resource.RLIMIT_STACK)
    try:
        resource.setrlimit(resource.RLIMIT_STACK, (hard, hard))
    except (ValueError, OSError):
        return


def install_snapshot(compiler_root: Path, prefix: Path, environment: dict[str, str]) -> Path:
    """Take the compiler's installable snapshot with its scripts/install_stage1.sh."""
    subprocess.run(["bash", "scripts/install_stage1.sh"], cwd=compiler_root, check=True,
                   env=dict(environment, ELISAC_PREFIX=str(prefix)))
    return prefix / "stage1"


def build_package_manager(root: Path, snapshot: Path, environment: dict[str, str]) -> Path:
    """Build elisapkg from this checkout with the snapshot's compiler."""
    subprocess.run(["./scripts/build.sh"], cwd=root, check=True, preexec_fn=raise_stack_limit,
                   env=dict(environment, ELISA_COMPILER_ROOT=str(snapshot)))
    return root / "build" / "elisapkg"
