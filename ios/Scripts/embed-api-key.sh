#!/bin/sh
# Runs after Copy Bundle Resources and before signing. Never echo the value.
set +x
set -eu
dest="${TARGET_BUILD_DIR:?}/${UNLOCALIZED_RESOURCES_FOLDER_PATH:?}/RockyAPIKey.txt"
key=''
if [ "${ROCKY_PUBLIC_BUILD:-}" != YES ]; then
    key=$(/usr/bin/security find-generic-password -a "$USER" -s com.team3.rocky.build -w 2>/dev/null) || key=''
fi

# Always replace the resource, including when reusing a previously keyed build folder.
printf '%s' '' > "$dest"
if [ -z "$key" ]; then
    if [ "$PLATFORM_NAME" = iphonesimulator ] && [ "$CONFIGURATION" = Debug ]; then
        exit 0
    fi
    echo 'error: Missing ROCKY build key. Follow the Mac Keychain setup in ios/README.md.' >&2
    exit 1
fi
case "$key" in
    *[[:space:][:cntrl:]]*)
        echo 'error: The ROCKY build key contains whitespace or control characters.' >&2
        exit 1 ;;
esac
printf '%s' "$key" > "$dest"
