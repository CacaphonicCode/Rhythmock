"""Build Magic, the long-established open-source layout tool whose extractor rhythmock's
parasitic capacitance model follows, with its technology file for GF180MCU.

    pixi run build-magic          (in the project's top folder)

Magic (http://opencircuitdesign.com/magic, https://github.com/RTimothyEdwards/magic, its
own BSD-style licence) is built from source at a fixed version: the kit's current
technology file needs a newer Magic than any ready-made package has. The compiler and
libraries are those of the pixi environment `magic-build` (pixi.toml in the top folder);
nothing is installed on the computer itself. Everything this makes is in `.pixi/magic`
of the project:

    .pixi/magic/inst/bin/magic        the program (rhythmock.magic.program() finds it)
    .pixi/magic/tech/gf180mcuC.tech   Magic's description of the kit

The technology file comes from open_pdks (Apache 2.0), from the same commit the kit's
parasitic values in pdk.toml were taken from. open_pdks keeps one source for all variants
of the kit, with conditions (#ifdef METALS5 ...); `select_variant()` below picks the lines
of one variant (rhythmock's own small version of open_pdks' preprocessor, so no downloaded
script is run). The kit here is variant C: five metals, the top one 0.9 um.

The project folder's path must not have a space in it (as for FasterCap): the build then
stops before it downloads anything. The steps shared with the other builds:
tools/build_from_source.py.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[2]
FOLDER = PROJECT / ".pixi" / "magic"
ENVIRONMENT = "magic-build"
TASK = "build-magic"

sys.path.insert(0, str(HERE.parent))
import build_from_source as common  # noqa: E402  (tools/build_from_source.py)

MAGIC_ORIGIN = "https://github.com/RTimothyEdwards/magic.git"
MAGIC_COMMIT = "6ca126a72484ac58d1a7116fe5a32ce162b9a15c"          # tag 8.3.709
MAGIC_VERSION = "8.3 revision 709"

# The kit's Magic technology sources in open_pdks, at the commit pdk.toml's values are from.
OPEN_PDKS = "https://raw.githubusercontent.com/fossi-foundation/open-pdks/{commit}/gf180mcu/magic/{file}"
OPEN_PDKS_COMMIT = "2fdf40d5736413bb321c31418462aefc17b919b8"
TECH_SOURCES = {                                                   # file: sha256
    "gf180mcu.tech": "74f776ff163c28ea0f6cb7bf334048ad071aec7e8070a381ffac9f43838f9350",
    "gf180mcu-cifout.tech": "a3d234856604296d5e758f0a742d795e766a772af4dc77c83517ec9940257b32",
    "gf180mcu-cifin.tech": "3970c5a5ed660a559c9af12ad6c33dcda01b0d22fcbb18cf08acee04973c5c7b",
    "gf180mcu-drc.tech": "2bcc73f73650bfa3d36480e7db59908334960c730130f29b3a0c97ecce465a7a",
    "gf180mcu-extract.tech": "e8ab78e8f3c61b43d00ef493d247700ff76477ad6e9b84d2aebafde62be61fb8",
}
# open_pdks' Makefile: gf180mcuC = METALS5 | MIM | THICKMET0P9 | HRPOLY1K
VARIANT = "gf180mcuC"
VARIANT_OPTIONS = ("METALS5", "MIM", "THICKMET0P9", "HRPOLY1K")


def main():
    args = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    args.add_argument("--inside", action="store_true", help="(used by this script) build, with the tools at hand")
    if args.parse_args().inside:
        build(FOLDER)
    else:
        common.check_and_build(PROJECT, HERE / "build.py", FOLDER, ENVIRONMENT, "Magic", TASK, "about 1 GB")
        print(f"\nMagic is built: {FOLDER / 'inst' / 'bin' / 'magic'}")


def why_not_here(project: Path, platform: str) -> str | None:
    """Why Magic cannot be built in this project folder on this kind of computer (the
    text to stop with), or None if it can."""
    return common.why_not_here(project, platform, "Magic", TASK)


# ------------------------------------------------------------- the technology file
def select_variant(text: str, options: set[str], names: dict[str, str]) -> str:
    """The lines of one kit variant out of an open_pdks source: `#ifdef A || B`,
    `#elseif defined(C)`, `#else`, `#endif` choose by `options`; `#define` / `#undef`
    change them; lines starting with `###` are notes to the preprocessor and dropped;
    every other line is kept, with `names` replaced in it."""
    out: list[str] = []
    open_blocks: list[list[bool]] = []          # per #ifdef: [a branch was taken, this branch is on, the surroundings are on]
    options = set(options)
    for number, line in enumerate(text.splitlines(), 1):
        directive = re.match(r"#(ifdef|ifndef|if|elseif|else|endif|define|undef)\b(.*)", line)
        on = all(block[1] for block in open_blocks)
        if directive:
            word, rest = directive.group(1), directive.group(2).strip()
            if word in ("ifdef", "ifndef", "if"):
                taken = on and (_holds(rest, options) != (word == "ifndef"))
                open_blocks.append([taken, taken, on])
            elif word in ("elseif", "else", "endif"):
                if not open_blocks:
                    raise ValueError(f"line {number}: #{word} without #ifdef")
                block = open_blocks[-1]
                if word == "endif":
                    open_blocks.pop()
                else:
                    block[1] = block[2] and not block[0] and (word == "else" or _holds(rest, options))
                    block[0] = block[0] or block[1]
            elif on and word == "define":
                options.add(rest.split()[0])
            elif on and word == "undef":
                options.discard(rest.split()[0])
            continue
        if not on or re.match(r"###[^#]*$", line):
            continue
        for name, value in names.items():
            line = line.replace(name, value)
        out.append(line)
    if open_blocks:
        raise ValueError("an #ifdef is not closed")
    return "\n".join(out) + "\n"


def _holds(condition: str, options: set[str]) -> bool:
    """`A || B`, `MIM && METALS5`, `defined (X)`, `(A || B)`, `!A`."""
    condition = re.sub(r"defined\s*\(\s*(\w+)\s*\)", r"\1", condition)
    tokens = re.findall(r"\w+|\|\||&&|!|\(|\)", condition)
    if "".join(tokens) != re.sub(r"\s", "", condition):
        raise ValueError(f"condition not understood: {condition}")
    words = {"||": "or", "&&": "and", "!": "not", "(": "(", ")": ")"}
    return bool(eval(" ".join(words.get(t) or str(t in options) for t in tokens), {"__builtins__": {}}))


def technology(folder: Path) -> Path:
    """Download open_pdks' sources (checked against their checksums) and write the
    variant's technology file with the files it includes. Returns the main file."""
    sources = folder / "open_pdks"
    sources.mkdir(exist_ok=True)
    tech = folder / "tech"
    tech.mkdir(exist_ok=True)
    for file, checksum in TECH_SOURCES.items():
        kept = sources / file
        if not kept.is_file() or hashlib.sha256(kept.read_bytes()).hexdigest() != checksum:
            url = OPEN_PDKS.format(commit=OPEN_PDKS_COMMIT, file=file)
            print(f"downloading {url}", flush=True)
            data = urllib.request.urlopen(url, timeout=120).read()
            if hashlib.sha256(data).hexdigest() != checksum:
                sys.exit(f"{url} is not the file this script was written for (its checksum differs)")
            kept.write_bytes(data)
        made = select_variant(kept.read_text(), set(VARIANT_OPTIONS),
                              {"TECHNAME": VARIANT, "REVISION": OPEN_PDKS_COMMIT[:8]})
        (tech / file.replace("gf180mcu", VARIANT, 1)).write_text(made)
    return tech / f"{VARIANT}.tech"


# ------------------------------------------------------------- inside: the build
def build(folder: Path):
    tech = technology(folder)
    source = folder / "src"
    inst = folder / "inst"
    if common.start_afresh_if_moved(folder, inst) and (source / ".git").exists():
        common.run(["git", "-C", str(source), "clean", "-xfdq"])  # its configuration names the old place
    if common.fetch(source, MAGIC_ORIGIN, MAGIC_COMMIT, whole_history=False):
        common.run(["git", "-C", str(source), "clean", "-xfdq"])       # another version was built here before
    prefix = sys.prefix                                   # the build tools' environment
    if not (source / "defs.mak").is_file():
        common.run(["./configure", f"--prefix={inst}", f"--with-tcl={prefix}/lib", f"--with-tk={prefix}/lib",
                    f"--x-includes={prefix}/include", f"--x-libraries={prefix}/lib",
                    "--with-opengl=no", "--with-cairo=no",          # no window is ever opened here
                    "--disable-readline", "--disable-magic-builddate"], cwd=source, stdout=_log(folder, "configure"))
    common.run(["make", f"-j{os.cpu_count() or 2}"], cwd=source, stdout=_log(folder, "make"), stderr=subprocess.STDOUT)
    common.run(["make", "install"], cwd=source, stdout=_log(folder, "install"), stderr=subprocess.STDOUT)
    program = inst / "bin" / "magic"
    said = subprocess.run([str(program), "-dnull", "-noconsole", "-T", str(tech)], input="quit -noprompt\n",
                          capture_output=True, text=True,
                          env={k: v for k, v in os.environ.items() if k != "CAD_ROOT"})    # another Magic's folder
    said = said.stdout + said.stderr
    if f"Magic {MAGIC_VERSION}" not in said or f'Using technology "{VARIANT}"' not in said or "rror" in said:
        sys.exit(f"{program} was built but does not start with {tech}:\n{said}")
    common.mark_built(folder)
    print(f"Magic {MAGIC_VERSION}, technology {VARIANT} (open_pdks {OPEN_PDKS_COMMIT[:8]})")


def _log(folder: Path, step: str):
    path = folder / f"{step}.log"
    print(f"(output of the next step: {path})", flush=True)
    return path.open("w")


if __name__ == "__main__":
    main()
