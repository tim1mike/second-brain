#!/bin/sh
set -eu
cd "$(dirname "$0")"
./menubar/build.sh
open "$HOME/Applications/Second Brain.app"
