#!/bin/bash
# Start Backend API

# Get PUID/PGID
PUID=${PUID:-911}
PGID=${PGID:-911}
BASH_SOURCE=${BASH_SOURCE:-$0}

add_user() {
    groupmod -o -g "$PGID" abc
    usermod -o -u "$PUID" abc
}

# A full pass on /app/data is slow when the folder contains many recipe images. The startup waits for the
# full pass only if /app/data, or an item directly in it, has an incorrect owner.
# chown -R changes the owner of a folder after its contents. Thus, this check also finds an interrupted pass.
fix_ownership() {
    find /app -path /app/data -prune -o -exec chown -h "$PUID:$PGID" {} +

    if [ -n "$(find /app/data -maxdepth 1 \( ! -uid "$PUID" -o ! -gid "$PGID" \) -print -quit)" ]; then
        echo "Set the owner of /app/data to $PUID:$PGID. This can take some minutes."
        chown -R "$PUID:$PGID" /app/data
    else
        fix_ownership_later &
    fi
}

# This function runs as root while the app operates. -execdir and -h prevent changes through symlinks.
fix_ownership_later() {
    sleep 600
    ionice -c 3 nice -n 19 find /app/data \( ! -uid "$PUID" -o ! -gid "$PGID" \) \
        -execdir chown -h "$PUID:$PGID" {} +
    echo "The owner check of /app/data is complete"
}

change_user() {
    if [ "$(id -u)" = $PUID ]; then
        echo "
        User uid:    $PUID
        User gid:    $PGID
        "
    elif [ "$(id -u)" = "0" ]; then
        # If container is started as root then create a new user and switch to it
        add_user
        fix_ownership

        echo "Switching to dedicated user"
        exec gosu $PUID "$BASH_SOURCE" "$@"
    fi
}

init() {
    # $MEALIE_HOME directory
    cd /app

    # Activate our virtual environment here
    . /opt/mealie/bin/activate
}

load_secrets() {
    # Each of these environment variables will support a `_FILE` suffix that allows
    # for setting the environment variable through the Docker Compose secret
    # pattern.
    local -a secret_supported_vars=(
        "POSTGRES_USER"
        "POSTGRES_PASSWORD"
        "POSTGRES_SERVER"
        "POSTGRES_PORT"
        "POSTGRES_DB"
        "POSTGRES_URL_OVERRIDE"

        "SMTP_HOST"
        "SMTP_PORT"
        "SMTP_USER"
        "SMTP_PASSWORD"

        "LDAP_SERVER_URL"
        "LDAP_QUERY_PASSWORD"

        "OIDC_CONFIGURATION_URL"
        "OIDC_CLIENT_ID"
        "OIDC_NATIVE_CLIENT_ID"
        "OIDC_CLIENT_SECRET"
    )
    local var file_var secret_file secret_value

    # If any secrets are set, prefer them over base environment variables.
    for var in "${secret_supported_vars[@]}"; do
        file_var="${var}_FILE"
        if [ -n "${!file_var}" ]; then
            secret_file="${!file_var}"
            if [ ! -f "$secret_file" ] || [ ! -r "$secret_file" ]; then
                echo "ERROR: $file_var must point to a readable regular file." >&2
                return 1
            fi
            # Check the read separately: export would mask a failed substitution.
            if ! secret_value=$(cat -- "$secret_file" 2>/dev/null); then
                echo "ERROR: Unable to read the secret configured by $file_var." >&2
                return 1
            fi
            if [ -z "$secret_value" ]; then
                echo "WARN: The secret configured by $file_var is empty; using an empty value." >&2
            fi
            export "$var=$secret_value"
        fi
    done
}

change_user
init
# load_secrets yields on error with `return` not `exit` and set -e isn't in effect here so
#    we catch any non-zero exit codes from load_secrets and exit instead of letting startup
#    continue after missing/unreadable secrets.
load_secrets || exit 1

# Preserve HOST_IP from the environment. AppSettings supplies the default when unset.
exec mealie
