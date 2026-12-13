# Parse JVM options without relying on xargs quote handling.
# Keep every argument literal and preserve the original Gradle arguments.
options="$DEFAULT_JVM_OPTS $JAVA_OPTS $GRADLE_OPTS"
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

# JNI libraries are extracted into the Gradle user home, outside the package.
lumina_lib=$(CDPATH= cd -- "$APP_HOME/.." && pwd) || exit 1
export LD_LIBRARY_PATH="$lumina_lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
if [ -z "${TERMINFO:-}" ]; then
    export TERMINFO="$lumina_lib/../share/terminfo"
fi
# OpenJDK's Android account directory is not necessarily writable.
if [ -n "${HOME:-}" ] && [ -d "$HOME" ] && [ -w "$HOME" ]; then
    if [ -z "${GRADLE_USER_HOME:-}" ]; then
        export GRADLE_USER_HOME="$HOME/.gradle"
    fi
    set -- "-Duser.home=$HOME" "$@"
fi
if [ -n "${TMPDIR:-}" ] && [ -d "$TMPDIR" ] && [ -w "$TMPDIR" ]; then
    set -- "-Djava.io.tmpdir=$TMPDIR" "$@"
fi
exec "$JAVACMD" "$@"
