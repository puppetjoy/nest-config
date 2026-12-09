#!/bin/sh
#
# run_puppet
#
# Initiate a Puppet run without background agent conflicts
#

set -u

# Ordinary callers retain the historical 0/2 success mapping. Update acceptance
# must distinguish an applied catalog from an unchanged repeat. Validate before
# touching the agent service or acquiring a lock.
preserve_detailed_exit=${PUPPET_PRESERVE_DETAILED_EXIT:-false}
case "$preserve_detailed_exit" in
  true|false) ;;
  *)
    printf '%s\n' 'Invalid Puppet detailed-exit selection' >&2
    exit 1
    ;;
esac

revision=${PUPPET_EXPECTED_REVISION-}
digest=${PUPPET_CATALOG_SHA256-}
catalog_dir=
guarded=false
if [ "${PUPPET_EXPECTED_REVISION+x}${PUPPET_CATALOG_SHA256+x}" != '' ]; then
  for token in "$revision" "$digest"; do
    case "$token" in *[!0123456789abcdef]*) exit 1 ;; esac
  done
  if [ "${#revision}" -ne 40 ] || [ "${#digest}" -ne 64 ] || [ "$#" -ne 0 ]; then
    printf '%s\n' 'Invalid guarded catalog binding' >&2
    exit 1
  fi
  guarded=true
fi

restore_launchd_puppet=false
cygwin=false

restore_launchd() {
  if [ -n "$catalog_dir" ]; then
    rm -rf -- "$catalog_dir"
  fi
  if [ "$restore_launchd_puppet" = true ]; then
    /bin/launchctl bootstrap system /Library/LaunchDaemons/org.voxpupuli.puppet.plist >/dev/null 2>&1 || true
  fi
}

trap restore_launchd EXIT

if [ "$guarded" = true ]; then
  [ "$(uname -s)" = Linux ] && [ "$(id -u)" = 0 ] && command -v flock >/dev/null 2>&1 || exit 1
  certname=$(puppet config print certname --section agent) || exit 1
  catalog_dir=$(ruby -rjson -rdigest -rtmpdir -rfileutils - "$revision" "$digest" "$certname" <<'RUBY'
revision, digest, certname = ARGV
root = '/var/lib/nest/puppet-catalogs'
dir = nil
begin
  raise ArgumentError unless /\A[a-z0-9][a-z0-9_.-]{0,252}\z/.match?(certname)
  path = root
  loop do
    info = File.lstat(path)
    raise ArgumentError unless info.directory? && info.uid == 0 && (info.mode & 0022).zero?
    break if path == '/'
    path = File.dirname(path)
  end
  bytes = File.open(File.join(root, "#{digest}.json"), File::RDONLY | File::NOFOLLOW | File::NONBLOCK) do |file|
    info = file.stat
    raise ArgumentError unless info.file? && info.uid == 0 && (info.mode & 0022).zero?
    file.binmode.read(32 * 1024 * 1024 + 1)
  end
  raise ArgumentError unless bytes && bytes.bytesize <= 32 * 1024 * 1024 && Digest::SHA256.hexdigest(bytes) == digest
  catalog = JSON.parse(bytes)
  raise ArgumentError unless catalog.is_a?(Hash) && catalog['name'] == certname &&
                             catalog['version'] == revision && catalog['environment'] == "accepted_#{revision}"
  dir = Dir.mktmpdir('.apply-', root)
  cache = File.join(dir, 'catalog')
  Dir.mkdir(cache, 0700)
  File.open(File.join(cache, "#{certname}.json"), 'wb', 0600) { |file| file.write(bytes) }
  puts dir
rescue SystemCallError, JSON::ParserError, ArgumentError
  FileUtils.remove_entry_secure(dir) if dir
  warn 'Guarded Puppet catalog is unavailable or does not match the binding'
  exit 1
end
RUBY
  ) || exit 1
  # A private local terminus cannot retrieve a different catalog from the compiler.
  set -- --client_datadir "$catalog_dir" --use_cached_catalog --catalog_terminus json \
    --no-usecacheonfailure --no-pluginsync --strict_environment_mode --environment "accepted_$revision"
fi

case "$(uname -s)" in
  CYGWIN*)
    # Use the native agent's supported environment wrapper, not Cygwin Ruby.
    # The elevated Windows SSH token does not use Unix sudo/root escalation.
    cygwin=true
    puppet_bin='/cygdrive/c/Program Files/Puppet Labs/Puppet/bin/puppet.bat'
    if [ ! -f "$puppet_bin" ]; then
      echo 'Unable to find native Windows Puppet executable' >&2
      exit 1
    fi
    ;;
  Darwin)
    # Match the managed cron runner; SSH sessions otherwise use US-ASCII,
    # which makes Facter reject non-ASCII Homebrew/application metadata.
    export LANG=en_US.UTF-8
    export LC_ALL=en_US.UTF-8
    puppet_bin=/opt/puppetlabs/bin/puppet

    if [ ! -x "$puppet_bin" ]; then
      puppet_bin=$(command -v puppet 2>/dev/null || true)
    fi

    if [ -z "$puppet_bin" ]; then
      echo 'Unable to find Puppet executable' >&2
      exit 1
    fi

    if /bin/launchctl print system/puppet >/dev/null 2>&1; then
      /bin/launchctl bootout system /Library/LaunchDaemons/org.voxpupuli.puppet.plist
      restore_launchd_puppet=true
    fi
    ;;
  *)
    puppet_bin=$(command -v puppet 2>/dev/null || true)

    if [ -z "$puppet_bin" ] && [ -x /opt/puppetlabs/bin/puppet ]; then
      puppet_bin=/opt/puppetlabs/bin/puppet
    fi

    if [ -z "$puppet_bin" ]; then
      echo 'Unable to find Puppet executable' >&2
      exit 1
    fi

    if [ "$guarded" = false ] && command -v systemctl >/dev/null 2>&1 && systemctl -q is-active puppet-run.timer; then
      systemctl stop puppet-run
    fi
    ;;
esac

# PUPPET_EXTRA_ARGS is already shell-quoted by the Bolt plan so it can carry
# optional arguments such as --environment, --noop, or --tags.
puppet_extra_args=${PUPPET_EXTRA_ARGS:-}

run_puppet() {
  if [ "$cygwin" = true ]; then
    powershell.exe -NoProfile -NonInteractive -Command \
      "& 'C:/Program Files/Puppet Labs/Puppet/bin/puppet.bat' agent --test ${puppet_extra_args}; exit \$LASTEXITCODE"
    return $?
  fi
  # shellcheck disable=SC2086
  "$puppet_bin" agent --test $puppet_extra_args "$@"
}

# Accepted Agent Request follow-through can fan out into multiple workers.
# Serialize managed Puppet runs per target host so concurrent review-accepted
# tasks wait their turn instead of racing catalog applies and Hermes refreshes.
if command -v flock >/dev/null 2>&1; then
  lock_file=${PUPPET_AGENT_LOCK_FILE:-/tmp/nest-puppet-agent.lock}
  exec 9>"$lock_file"
  if ! flock -n 9; then
    echo "Waiting for Puppet agent lock: $lock_file" >&2
    flock 9 || exit 1
  fi
fi

guarded_scheduler_quiet() {
  for unit in puppet-run.timer puppet-run.service; do
    state=$(systemctl show "$unit" --property=ActiveState --value) || return 1
    [ "$state" = inactive ] || return 1
    job=$(systemctl show "$unit" --property=Job --value) || return 1
    case "$job" in ''|0) ;; *) return 1 ;; esac
  done
  for property in MainPID ControlPID; do
    pid=$(systemctl show puppet-run.service --property="$property" --value) || return 1
    [ "$pid" = 0 ] || return 1
  done
}

# The timer's service invokes Puppet directly and does not share this lock.
# The caller must keep scheduled activation held; this check only observes it.
if [ "$guarded" = true ] && ! guarded_scheduler_quiet; then
  printf '%s\n' 'Guarded Puppet run requires an inactive scheduler and writer with no queued jobs' >&2
  exit 1
fi

run_puppet "$@"
status=$?

if [ "$status" -eq 2 ] && [ "$preserve_detailed_exit" = false ]; then
  exit 0
fi

exit "$status"
