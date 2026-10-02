#!/bin/sh
# Run the app's tests.
#
# With only the Command Line Tools installed (no Xcode), SwiftPM does not put
# Apple's Testing framework on the search path, and the tests fail to compile
# with "no such module 'Testing'". Naming the folder it lives in fixes that.
# The native build system is needed for the reason CLAUDE.md gives: the
# default one refuses to code-sign the test bundle over the fixture's
# com.apple.provenance attribute.
set -e
cd "$(dirname "$0")"
TOOLS=/Library/Developer/CommandLineTools/Library/Developer
if [ -d "$TOOLS/Frameworks/Testing.framework" ] && ! xcode-select -p | grep -q Xcode.app; then
    exec swift test --build-system native \
        -Xswiftc -F"$TOOLS/Frameworks" -Xlinker -F"$TOOLS/Frameworks" \
        -Xlinker -rpath -Xlinker "$TOOLS/Frameworks" \
        -Xlinker -rpath -Xlinker "$TOOLS/usr/lib" "$@"
fi
exec swift test --build-system native "$@"
