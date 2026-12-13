# Parse JVM options without relying on xargs quote handling.
# Keep every argument literal and preserve the original Gradle arguments.
options="-Dorg.gradle.native=false $DEFAULT_JVM_OPTS $JAVA_OPTS $GRADLE_OPTS"
original_count=$#
word=
quote=
started=false
while [ -n "$options" ]; do
    tail=${options#?}
    char=${options%"$tail"}
    options=$tail
    if [ -n "$quote" ]; then
        if [ "$char" = "$quote" ]; then
            quote=
        else
            word=$word$char
        fi
        continue
    fi
    case "$char" in
        "'"|'"')
            quote=$char
            started=true
            ;;
        '\')
            [ -n "$options" ] || die "Trailing backslash in JVM options"
            tail=${options#?}
            word=$word${options%"$tail"}
            options=$tail
            started=true
            ;;
        [[:space:]])
            if "$started"; then
                set -- "$@" "$word"
                word=
                started=false
            fi
            ;;
        *)
            word=$word$char
            started=true
            ;;
    esac
done
[ -z "$quote" ] || die "Unmatched quote in JVM options"
if "$started"; then
    set -- "$@" "$word"
fi
while [ "$original_count" -gt 0 ]; do
    arg=$1
    shift
    set -- "$@" "$arg"
    original_count=$((original_count - 1))
done

exec "$JAVACMD" "$@"
