#!/bin/bash
# What a shell says about a command that isn't there: which package has it. Its data is made here, from the archive as
# it was at SNAPSHOT, so it answers before the first `apt update` and without a network. After packages.sh, which
# leaves its sources in $RUN.
# shellcheck source-path=SCRIPTDIR source=common.sh
. "$(dirname "$0")/common.sh"
if ! command -v apt-get > /dev/null; then
    echo "command-not-found: Fedora's asks PackageKit over the network, so the image goes without it"; exit 0
fi
apt=(apt-get -q -y -o "Dir::Etc::SourceList=$RUN/stage.sources" -o Dir::Etc::SourceParts=- -o "Dir::State::Lists=$RUN/lists" -o Acquire::Retries=5)
if [[ -e /etc/apt/apt.conf.d/50apt-file.conf ]]; then
    # Debian has no list of commands: they come from the lists of every package's files, about 80 MB.
    retry "${apt[@]}" -o Acquire::IndexTargets::deb::Contents-deb::DefaultEnabled=true update --error-on=any
    cat > /etc/apt/apt.conf.d/60cove-no-contents <<'CONF'
// `apt update` leaves out the lists of every package's files, about 80 MB, so it stays quick. command-not-found then
// goes on with the data that came with the image. Remove this file to renew that data, and to use apt-file.
Acquire::IndexTargets::deb::Contents-deb::DefaultEnabled "false";
Acquire::IndexTargets::deb::Contents-deb-legacy::DefaultEnabled "false";
CONF
    shopt -s nullglob; lists=("$RUN"/lists/*_Contents-*)
else
    shopt -s nullglob; lists=("$RUN"/lists/*_cnf_Commands-*)
fi
[[ ${#lists[@]} -gt 0 ]] || { echo "command-not-found: no list of commands" >&2; exit 1; }
db=/var/lib/command-not-found/commands.db
/usr/bin/python3 -B - "$db" "${lists[@]}" <<'P'
import sqlite3
import sys
sys.path.append("/usr/share/command-not-found")
from CommandNotFound.db.creator import DbCreator
db, *lists = sys.argv[1:]
DbCreator(lists).create(db)
number = sqlite3.connect(db).execute("select count(*) from commands").fetchone()[0]
print(f"command-not-found: {number} commands")
sys.exit(number < 10000)
P
# It names the build's lists; without it the next `apt update` with lists makes the data anew.
rm -f "$db.metadata"
chmod 0644 "$db"
# Now, as apt has it in a VM.
! apt-get indextargets --format '$(CREATED_BY)' 'DefaultEnabled: yes' | grep -q Contents \
    || { echo "command-not-found: apt would still fetch the lists of files" >&2; exit 1; }
