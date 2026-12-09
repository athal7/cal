# cal-automation

Calendar automations using [`ical`](https://github.com/BRO3886/ical). The `cal-automation` command provides `sync`, `lunch`, `family`, `babysitter`, and `digest`; `sync` also runs the lunch guard.

## Install

```sh
brew install athal7/tap/cal-automation
cal-automation --help
```

The formula installs Python and the `icalendar` library. The external [`ical`](https://github.com/BRO3886/ical) CLI must be on `PATH`; `babysitter` and `digest` also require `remindctl`. Calendar access and Reminders permissions belong to those host tools.

## Configure

Create `$XDG_CONFIG_HOME/cal/config.json`, or `~/.config/cal/config.json` when `XDG_CONFIG_HOME` is unset or relative. The file must contain a JSON object. Keep it private: it contains your calendar names and feed URLs. For example:

```sh
config_home="${XDG_CONFIG_HOME:-$HOME/.config}"
case "$config_home" in /*) ;; *) config_home="$HOME/.config" ;; esac
mkdir -p "$config_home/cal"
# Write your JSON there, then restrict access:
chmod 600 "$config_home/cal/config.json"
```

Example `config.json` (replace names, URLs, and list names with your own):

```json
{
  "calendars": {
    "personal": {
      "name": "Personal",
      "sync_to": ["work"],
      "family_scheduler_target": true,
      "babysitter_check": true
    },
    "work": {
      "name": "Work",
      "sync_to": ["personal"],
      "lunch_guard": true,
      "inbound_start": 9,
      "inbound_end": 17,
      "inbound_days": ["mon", "tue", "wed", "thu", "fri"],
      "ignore_patterns": ["Do Not Copy"],
      "title_mappings": {"planning": "Busy"},
      "default_title": "Busy",
      "ooo_all_day": true
    }
  },
  "feeds": {"community": "https://example.com/calendar.ics"},
  "sites": {
    "events": {
      "strategy": "tribe_rest",
      "base_url": "https://events.example.com",
      "categories": ["family"],
      "days": 14
    }
  },
  "reminders": {"personal": {"name": "Personal", "babysitter_reminders": true, "family_digest_reminders": true}}
}
```

`calendars` is keyed by your own labels; each calendar needs an `ical` name. `sync_to` names destination labels. Optional sync settings include `lookahead_weeks`, `ignore_patterns`, `passthrough`, `ooo_all_day`, `default_title`, `title_mappings`, and destination `inbound_start`, `inbound_end`, `inbound_days` (three-letter weekday names). `syncExclude` maps exact event titles to source labels under `calendars`. `lunch_guard`, `family_scheduler_target`, and `babysitter_check` select calendars for those jobs; `babysitter_ignore_patterns` filters titles. `feeds` maps labels to ICS URLs. `sites` maps labels to API configurations: `tribe_rest` uses `base_url`, optional `categories` and `days`; `communico` uses `base_url`, optional `client`, `ages`, and `days`. `reminders` maps labels to lists with `name`; mark the target with `babysitter_reminders` and/or `family_digest_reminders`.

Sync creates or keeps destination holds only for events you created or invitations you accepted. Tentative/maybe, declined, pending, and canceled events do not create holds; existing managed holds for them are removed on the next sync.

The lunch guard remembers appointments it has observed in `~/.local/share/lunch-guard/state.json`; if you delete one, it will not recreate it for that calendar day. This state is local to the user account running the automation.
Run only the subcommands you configure: `cal-automation sync`, `cal-automation family`, `cal-automation babysitter`, `cal-automation digest`, or `cal-automation lunch`. `digest` files one reminder listing the next seven days of the `family_scheduler_target` calendar into the `family_digest_reminders` list, replacing the previous digest; pass `--dry-run` to print it instead. A missing, malformed, or non-object config fails instead of silently skipping scheduled work.

Run the tests from a checkout with `python3 -m unittest discover -s tests -q`.

## Releases

Conventional Commits on `main` run tests and a package build before the release workflow tags the next version and creates a GitHub release. Package versions come from Git tags; there is no version-bump pull request. The [Homebrew tap](https://github.com/athal7/homebrew-tap) checks for new tags daily and updates the `cal-automation` formula. Run `brew update && brew upgrade cal-automation` to install a newer release after the tap has updated.

Licensed under [MIT](LICENSE).