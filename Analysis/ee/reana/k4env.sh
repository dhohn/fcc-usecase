#!/bin/bash
# Run a command inside the Key4hep environment from CVMFS.
#
# Usage: k4env.sh <key4hep-release> [-C <dir>] <command> [args...]
#   <key4hep-release> is a release date such as 2026-04-08, or "latest".
#   -C <dir> changes into <dir> (created if missing) before running <command>.

release="$1"
shift
workdir=""
if [ "${1:-}" = "-C" ]; then
    workdir="$2"
    shift 2
fi
cmd=("$@")

# REANA's CWL engine sets TMPDIR to a directory it never creates in the job
# pod; compilers (e.g. gfortran in WHIZARD) then can't write their temp files.
[ -n "${TMPDIR:-}" ] && mkdir -p "${TMPDIR}"

# setup.sh reads the positional parameters, so hand it only the release flag
# (a bare `source` would forward this script's arguments to it).
if [ "${release}" = "latest" ]; then
    set --
else
    set -- -r "${release}"
fi
# shellcheck disable=SC1091
source /cvmfs/sw.hsf.org/key4hep/setup.sh "$@" || {
    echo "k4env.sh: failed to set up Key4hep release '${release}'" >&2
    exit 1
}

if ! command -v k4run >/dev/null; then
    echo "k4env.sh: Key4hep tools not found after setup" >&2
    exit 1
fi

if [ -n "${workdir}" ]; then
    mkdir -p "${workdir}" && cd "${workdir}" || exit 1
fi

exec "${cmd[@]}"
