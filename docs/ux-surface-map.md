<!-- Generated from docs/ux-surfaces.yaml by scripts/ux_surface_map.py. Do not edit: change the map and re-run. -->

# UX surface map: local-llm-hub-lite

Every surface a person can reach in this app, each under a stable id that its root element carries as `data-surface`. Each area has a diagram of how its surfaces connect; a rounded node is a surface in another area.

The admin SPA served at /admin/ is one page with three tabs, Hub, Models and Play, switched by the floating nav pill (a left rail from 1100 px on a fine pointer). A folded card is a native details disclosure, so Enter and Space on its summary open and close it; a sheet closes on its close button or Esc. Loopback callers are trusted and never see the sign-in sheet; a caller from another address sees it on the first 401. Settings has no tab of its own; the gear in every tab's header opens it. The text-size and theme choices are stored in the browser (localStorage), the open tab too, and the Models tab's Active only filter. A ?token= query parameter on the page URL is stored as the bearer token and then stripped from the address bar.

Walked 2026-11-18 against build `03ee6f3`, at widths 390, 1280, themes light, dark.

## Areas

| Area | Surfaces |
|---|---|
| [Chrome](#chrome) | 10 |
| [Hub tab](#hub-tab) | 10 |
| [Models tab](#models-tab) | 5 |
| [Play tab](#play-tab) | 5 |
| [Settings](#settings) | 9 |
| [Keys and gestures](#keys-and-gestures) | 1 |

## Chrome

What every tab shares. The nav, the tab header, the build footer, the toast and the two banners or sheets that can appear over any tab.

```mermaid
flowchart LR
  s0["Nav"]
  s1["Tab header"]
  s2["Toast"]
  s3["Confirm dialog"]
  s4["Info sheet"]
  s5["Build readout"]
  s6["Update banner"]
  s7["Startup update toast"]
  s8["Sign-in sheet"]
  s9["Token in the address"]
  s10(["Hub tab · Hub tab"])
  s29(["Models tab · Models tab"])
  s34(["Play tab · Play tab"])
  s20(["Settings page · Settings"])
  s12(["Activity · Hub tab"])
  s25(["Health and install · Settings"])
  s31(["Backend tile · Models tab"])
  s35(["Playground · Play tab"])
  s0 -->|"Hub"| s10
  s0 -->|"Models"| s29
  s0 -->|"Play"| s34
  s1 -->|"gear"| s20
  s8 -->|"Signed in."| s2
  s12 -->|"info button"| s4
  s25 -->|"Fix, Fix all"| s2
  s31 -->|"Force stop"| s3
  s31 -->|"Start, Stop, Ping"| s2
  s35 -->|"validation or failure"| s2
```

### `chrome.nav` Nav

- **Root:** `data-surface`
- **Reach:** always on screen
- **Holds:** three tabs in order, Hub, Models and Play, each a glyph over its label
- **Does:**
  - switches the visible tab and remembers it for the next visit
  - starts the Hub tab's event streams when Hub opens and stops them when it closes
- **Phone:** a floating pill at the top of the screen
- **Desktop:** a left rail from 1100 px
- **Why:** the fleet navigation contract, a floating pill on a phone and a left rail on a wide fine pointer
- **Leads to:**
  - [Hub tab](#hubscreen-hub-tab) (Hub)
  - [Models tab](#modelsscreen-models-tab) (Models)
  - [Play tab](#playgroundscreen-play-tab) (Play)

### `chrome.header` Tab header

- **Root:** `data-surface`
- **Reach:** the first card of every tab
- **Holds:**
  - the tab's glyph and title
  - one live line, at most two exceptions, each in its tone, else one plain fact
  - the theme toggle, a moon or a sun
  - the Settings gear
- **Does:**
  - the toggle flips between light and dark and remembers the choice; the glyph shows the action
  - the gear opens Settings
- **States:**
  - Hub: an unreachable hub, the number of errors listed, or failing install checks; else the uptime
  - Models: failed or not confirmed backends; else how many are running; not confirmed when the read fails
  - Play: no chat models, or not confirmed when the read fails; else how many chat models there are
- **Why:** the fleet page header, the same on every tab, so Settings and the theme are never more than one tap away
- **Leads to:** [Settings page](#settingsdialog-settings-page) (gear)

### `chrome.toast` Toast

- **Root:** `data-surface`
- **Reach:** opens by itself after Start, Stop, Force stop, Ping, Fix, Fix all, a signed-in retry, and every validation or request failure
- **Holds:** one line of text, tinted only when it reports an error
- **Does:** hides itself after about 2 s, or 4.5 s for an error
- **States:** success and neutral messages render untinted, errors render tinted
- **Why:** one toast element at body level, outside the scrolling main, so it stays fixed on iOS

### `chrome.confirm-dialog` Confirm dialog

- **Root:** `data-surface`
- **Reach:** Force stop on an adopted or mismatched backend tile
- **Holds:** a title naming the action and the model, one line saying what it will do (for Force stop, the port and the process id that will be killed), and the action's own button
- **Does:** the action button runs it, the close button or Esc changes nothing
- **States:** the action button is the outlined danger button, never a filled one
- **Why:** one shared dialog for every destructive action, so it follows the theme and a phone browser cannot suppress it the way it can the native confirm

### `chrome.info-sheet` Info sheet

- **Root:** `data-surface`
- **Reach:** an info button beside a value that needs an explanation, such as the one on the Hub's Activity card
- **Holds:** a title and a few short paragraphs explaining one value
- **Does:** the close button or Esc closes it
- **Why:** an explanation lives one tap away instead of as a permanent footnote on the page

### `chrome.build-readout` Build readout

- **Root:** `data-surface`
- **Reach:** the foot of every tab
- **Holds:** the running build, "Build" followed by the short git sha and the build time
- **States:** reads "unknown" for the sha when the version endpoint is unreachable

### `app.update-banner` Update banner

- **Root:** `data-surface`
- **Reach:** appears over any tab when the server reports a newer build than the page booted with, checked every 5 min and when the tab becomes visible
- **Holds:**
  - the text "New version available"
  - Reload
  - a dismiss button
- **Does:**
  - Reload refreshes the page onto the new build
  - the dismiss button hides the banner until the server moves to yet another build
- **Why:** stamped by the vendored build-watch component, which builds the banner itself

### `app.startup-update` Startup update toast

- **Root:** `data-surface`
- **Reach:** appears over any tab once per hub start when the checkout is behind its remote, or when Update automatically is on and the check could not pull
- **Holds:**
  - the text "Update available" with Pull and restart
  - the text "Update downloaded" with Restart, after Update automatically pulled
  - the text "Not updated automatically" with the reason and no button, when the checkout is ahead, diverged, dirty, on another branch or unreadable, or a pull was refused
  - a dismiss button
- **Does:**
  - Pull and restart fast-forwards the checkout, runs the hub's own restart, confirms the new build and reloads the page
  - the dismiss button hides it until the hub starts again
  - never restarts without the tap
- **States:** nothing shows when the checkout is in sync, the check is still running after 60 s or its answer cannot be read
- **Why:** stamped by the vendored page-foot startup-update component, which builds the toast itself

### `shared.login` Sign-in sheet

- **Root:** `data-surface`
- **Reach:** opens by itself on any 401 from the admin API, which only a non-loopback caller without a valid bearer token gets
- **Holds:**
  - the title "Sign in" and the hint "This hub is locked. Enter the configured password."
  - a password field
  - the Sign in button, disabled until something is typed
- **Does:**
  - posts the password to /admin/api/login and stores the returned token
  - on success closes, shows a "Signed in." toast and reloads the hub, models and install data
- **States:** wrong password, not set up on this server, too many attempts (with the wait), cannot reach the app
- **Why:** the one fleet sign-in sheet, vendored so the password input exists nowhere else
- **Leads to:** [Toast](#chrometoast-toast) (Signed in.)

### `chrome.token-link` Token in the address

- **Root:** none — a query parameter read at boot, with nothing drawn
- **Reach:** opening /admin/?token=VALUE, the form the hub prints for a non-loopback client
- **Does:** stores the token as the bearer token for every later call and removes it from the address bar

## Hub tab

Whether the hub is serving and what it served. Only this tab holds the two event streams, which stop while another tab is open.

```mermaid
flowchart LR
  s10["Hub tab"]
  s11["Serving glance"]
  s12["Activity"]
  s13["No requests yet"]
  s14["No errors"]
  s15["Activity filters"]
  s16["Request sheet"]
  s17["By model sheet"]
  s18["Server log sheet"]
  s19["Copilot usage"]
  s0(["Nav · Chrome"])
  s4(["Info sheet · Chrome"])
  s34(["Play tab · Play tab"])
  s0 -->|"Hub"| s10
  s10 -->|"top card"| s11
  s10 -->|"Activity"| s12
  s10 -->|"Copilot usage"| s19
  s12 -->|"info button"| s4
  s12 -->|"Filters & sort"| s15
  s12 -->|"a row"| s16
  s12 -->|"By model"| s17
  s12 -->|"Server log"| s18
  s12 -->|"no requests"| s13
  s12 -->|"no errors"| s14
  s13 -->|"Send a test request"| s34
  s14 -->|"Send a test request"| s34
```

### `hub.screen` Hub tab

- **Root:** `data-surface`
- **Reach:** the Hub tab, the default on a first visit
- **Holds:**
  - the tab header
  - the Serving glance card
  - the Activity feed
  - Copilot usage, folded
- **States:** from 1100 px on a fine pointer, two columns across the window, the glance and Copilot usage on the left and Activity on the right
- **Why:** the tab answers "is the hub serving, and is anything failing" before any detail, and the detail sits one tap away in a sheet
- **Leads to:**
  - [Serving glance](#hubglance-serving-glance) (top card)
  - [Activity](#hubactivity-activity) (Activity)
  - [Copilot usage](#hubcopilot-usage-copilot-usage) (Copilot usage)

### `hub.glance` Serving glance

- **Root:** `data-surface`
- **Reach:** the Hub tab's first card under the header
- **Holds:**
  - the title "Serving" and the window the figures cover, "since start" and the uptime
  - three figures, Requests, Errors and Median latency, all since hub start
  - one load sparkline and a segmented control with the current CPU, GPU, RAM and VRAM percentages that picks which history it draws
  - a line with how long the hub has been up
- **Does:** the figures refresh from the hub's 4 s status poll; the sparkline from a 2 s stats poll while the Hub tab is open
- **States:**
  - dashes before the first answer, and "since start · not confirmed" when the hub cannot be read, never zeros
  - the Errors figure turns the attention colour when it is not zero
  - GPU and VRAM are left out of the control when no GPU is reported
  - a series with fewer than two samples shows its percentage with no line
- **Why:** the hub keeps no history beyond its own uptime, so the figures say which window they count

### `hub.activity` Activity

- **Root:** `data-surface`
- **Reach:** the Hub tab's feed card, right of the glance on a wide window, under it on a phone
- **Holds:**
  - an info button explaining the feed and that audio posted straight to the whisper port is not shown
  - a filter field that hides the rows whose text lacks what is typed, with the count in its placeholder
  - the Filters & sort button, with a badge while Errors is shown
  - the 50 newest requests, newest first, each row the model, its latency, the backend, the token counts and the caller (client id, else user agent, else "unknown caller"), and the time
  - a failed request's status as a chip
  - By model and Server log rows at the foot
- **Does:**
  - fills from an event stream that reconnects by itself and drops repeats
  - a row opens that request's sheet
- **States:**
  - Errors shows only the failed requests, with the start of each error
  - empty, see the two empty states
- **Leads to:**
  - [Info sheet](#chromeinfo-sheet-info-sheet) (info button)
  - [Activity filters](#hubfilters-sheet-activity-filters) (Filters & sort)
  - [Request sheet](#hubrequest-sheet-request-sheet) (a row)
  - [By model sheet](#hubby-model-sheet-by-model-sheet) (By model)
  - [Server log sheet](#hublog-sheet-server-log-sheet) (Server log)
  - [No requests yet](#hubrequests-empty-no-requests-yet) (no requests)
  - [No errors](#huberrors-empty-no-errors) (no errors)

### `hub.requests-empty` No requests yet

- **Root:** `data-surface`
- **Reach:** inside Activity, showing Requests, while the ring is empty
- **Holds:** a glyph, the line "No requests yet — the ring fills as clients call the hub." and a Send a test request button
- **Leads to:** [Play tab](#playgroundscreen-play-tab) (Send a test request)

### `hub.errors-empty` No errors

- **Root:** `data-surface`
- **Reach:** inside Activity, showing Errors, while no failed request is in the ring
- **Holds:** a check glyph, a line saying a failure shows here the moment a client gets a non-2xx answer, and a Send a test request button
- **Leads to:** [Play tab](#playgroundscreen-play-tab) (Send a test request)

### `hub.filters-sheet` Activity filters

- **Root:** `data-surface`
- **Reach:** the Filters & sort button in Activity
- **Holds:**
  - a Show control, Requests or Errors
  - Clear, which goes back to Requests, and Done
- **Does:** the choice applies as it changes

### `hub.request-sheet` Request sheet

- **Root:** `data-surface`
- **Reach:** a row in Activity
- **Holds:**
  - the model as its title
  - status, latency, tokens in and out, backend, path, stop reason, caller and time
  - the error, when the request failed
- **Does:** the close button or Esc closes it

### `hub.by-model-sheet` By model sheet

- **Root:** `data-surface`
- **Reach:** the By model row at the foot of Activity
- **Holds:**
  - a summary line, requests, error rate and the window
  - a table with one row per model and its requests, errors, median, slowest 5% and tokens in and out
  - a note that the counts reset when the hub restarts
- **States:**
  - a line under the table on a phone saying it scrolls sideways
  - the summary reads Not confirmed when the counters cannot be read
  - an empty table before any request

### `hub.log-sheet` Server log sheet

- **Root:** `data-surface`
- **Reach:** the Server log row at the foot of Activity
- **Holds:**
  - a Pause button that turns into Resume
  - the live tail of the hub's own log, 800 lines at most
- **Does:** Pause stops appending lines and Resume starts again, without closing the stream

### `hub.copilot-usage` Copilot usage

- **Root:** `data-surface`
- **Reach:** the Hub tab's card under the glance, folded
- **Holds:**
  - a table with Sessions and Requests over 7 and 30 days, for Copilot CLI and for VS Code chat
  - a line saying the numbers come from this computer's Copilot session files, with the date and time they were read
- **Does:** the files are read each time the card opens, never on a poll and never over the network
- **States:**
  - Reading… until the answer arrives
  - a number that cannot be established reads unknown, never 0, with the reason under the table
  - a note when a session file could not be read in full, or a session has no request total yet
  - usage unknown, one line, when the hub cannot be asked

## Models tab

One tile per backend the registry enables on this machine, and the role assignments.

```mermaid
flowchart LR
  s29["Models tab"]
  s30["Models card"]
  s31["Backend tile"]
  s32["No models"]
  s33["Model decisions"]
  s0(["Nav · Chrome"])
  s3(["Confirm dialog · Chrome"])
  s2(["Toast · Chrome"])
  s0 -->|"Models"| s29
  s29 -->|"Models"| s30
  s29 -->|"Model decisions"| s33
  s30 -->|"each backend"| s31
  s30 -->|"nothing to show"| s32
  s31 -->|"Force stop"| s3
  s31 -->|"Start, Stop, Ping"| s2
```

### `models.screen` Models tab

- **Root:** `data-surface`
- **Reach:** the Models tab
- **Holds:**
  - the Models card, open
  - Model decisions, folded
- **Leads to:**
  - [Models card](#modelslist-models-card) (Models)
  - [Model decisions](#modelsdecisions-model-decisions) (Model decisions)

### `models.list` Models card

- **Root:** `data-surface`
- **Reach:** the Models tab's first card under the header, open by default
- **Holds:**
  - an Active only toggle in the header
  - one explanatory line
  - one tile per enabled backend
- **Does:**
  - Active only hides tiles that are stopped, leaving loading, failed, adopted, mismatched, unknown and ready ones; the choice is remembered
  - refreshes every 5 s while the tab is open, keeping each tile's element so focus survives
- **States:** Active only is on by default, so a hub with nothing running opens on the empty state
- **Why:** the toggle sits in the card header so the filter is one tap from the list it filters
- **Leads to:**
  - [Backend tile](#modelsrow-backend-tile) (each backend)
  - [No models](#modelsempty-no-models) (nothing to show)

### `models.row` Backend tile

- **Root:** `data-surface`
- **Reach:** one per backend inside the Models card
- **Holds:**
  - the display name
  - a state pill, one of stopped, loading, running, adopted, mismatched, failed or unknown, or the backend name for an alias with no process of its own
  - Start, Stop and Ping glyph buttons, and Force stop on an adopted tile or a mismatched one the hub did not start
  - a meta line with the backend, the engine and exact runtime model for a Foundry Local row, the port, the process id beside Force stop, the mismatched, failed or unknown reason, the aliases and the estimated memory
  - a startup badge, eager or on-demand with its live word
- **Does:**
  - Start launches the backend and toasts, Stop ends it, Ping probes it and toasts the status and latency
  - Force stop asks first, then kills whatever holds the port
- **States:**
  - Start is on for a stopped or failed tile, Stop for anything the hub started or is loading, Ping once it serves
  - mismatched means the server on the port was started with another command line than the row now launches
  - an alias tile has Ping only
  - on-demand reads loaded while it answers and idle-unloaded when not
- **Why:** every control is a glyph with a title so a tile stays one line on a phone
- **Leads to:**
  - [Confirm dialog](#chromeconfirm-dialog-confirm-dialog) (Force stop)
  - [Toast](#chrometoast-toast) (Start, Stop, Ping)

### `models.empty` No models

- **Root:** `data-surface`
- **Reach:** inside the Models card when no tile is visible
- **Holds:** a glyph and one line
- **States:**
  - an empty registry reads "No models enabled for this host — check config/models.yaml."
  - a filter that hides every tile reads "No active models right now — turn off “Active only” to see the full list."

### `models.decisions` Model decisions

- **Root:** `data-surface`
- **Reach:** the Models tab's second card, folded
- **Holds:** a Roles list with each role and the model it resolves to, plus its fallbacks
- **Does:** reads the assignments only when opened, and again on each reopen, with no timer
- **States:**
  - while the call runs it reads "Loading…"
  - a failed call reads "Could not load role data."
  - with no roles it reads "No roles configured in config/models.yaml."

## Play tab

One-off requests through the admin API (never counted as client traffic in the hub's own request ring).

```mermaid
flowchart LR
  s34["Play tab"]
  s35["Playground"]
  s36["More options"]
  s37["Transcribe"]
  s38["File picker"]
  s0(["Nav · Chrome"])
  s13(["No requests yet · Hub tab"])
  s14(["No errors · Hub tab"])
  s2(["Toast · Chrome"])
  s0 -->|"Play"| s34
  s13 -->|"Send a test request"| s34
  s14 -->|"Send a test request"| s34
  s34 -->|"Playground"| s35
  s34 -->|"Transcribe"| s37
  s35 -->|"More options"| s36
  s35 -->|"validation or failure"| s2
  s37 -->|"Choose file"| s38
```

### `playground.screen` Play tab

- **Root:** `data-surface`
- **Reach:** the Play tab
- **Holds:** the Playground card and the Transcribe card, both folded
- **Leads to:**
  - [Playground](#playgroundtester-playground) (Playground)
  - [Transcribe](#playgroundtranscribe-transcribe) (Transcribe)

### `playground.tester` Playground

- **Root:** `data-surface`
- **Reach:** the Play tab's first card, folded
- **Holds:**
  - a model picker listing the chat backends
  - a System field and a Prompt field
  - More options
  - Send and Clear
  - the round-trip time, the Reply and a Usage grid of input, output and cache tokens
- **Does:**
  - Send posts the prompt and shows the reply, its time and its token usage
  - Clear empties the reply, the usage and the time
- **States:**
  - with no model or no prompt a toast says "Pick a model first." or "Prompt is empty." and nothing is sent
  - the reply reads "…" while waiting and "[status] message" on a failure
- **Leads to:**
  - [More options](#playgroundmore-options-more-options) (More options)
  - [Toast](#chrometoast-toast) (validation or failure)

### `playground.more-options` More options

- **Root:** `data-surface`
- **Reach:** the folded More options row inside the Playground card
- **Holds:** the Max tokens presets 256, 512, 2048 and 8192, and a number field
- **Does:** a preset fills the number field, and typing in the field lights the matching preset, or none

### `playground.transcribe` Transcribe

- **Root:** `data-surface`
- **Reach:** the Play tab's second card, folded
- **Holds:**
  - Choose file and the chosen name
  - Transcribe, disabled until a file is chosen
  - the round-trip time, the Transcript and the model that served it
- **Does:** Transcribe sends the audio through the hub and prints the text
- **States:** the transcript reads "…" while waiting and "[status] message" on a failure
- **Leads to:** [File picker](#playgroundfile-picker-file-picker) (Choose file)

### `playground.file-picker` File picker

- **Root:** none — the browser's own file chooser, which has no element
- **Reach:** Choose file in Transcribe
- **Does:** takes one audio file and shows its name beside the button

## Settings

The gear on every tab opens one full page. A row with a body opens it as a sheet over the page.

```mermaid
flowchart LR
  s20["Settings page"]
  s21["Display"]
  s22["Performance group"]
  s23["Worker pools"]
  s24["Health group"]
  s25["Health and install"]
  s26["Data structure group"]
  s27["Data structure sheet"]
  s28["About"]
  s1(["Tab header · Chrome"])
  s2(["Toast · Chrome"])
  s1 -->|"gear"| s20
  s20 --> s21
  s20 --> s22
  s20 --> s24
  s20 --> s26
  s20 --> s28
  s22 -->|"Worker pools"| s23
  s24 -->|"Health & install"| s25
  s25 -->|"Fix, Fix all"| s2
  s26 -->|"a database row"| s27
```

### `settings.dialog` Settings page

- **Root:** `data-surface`
- **Reach:** the gear in any tab's header
- **Holds:**
  - Display, Performance, Health, Data structure and About groups
  - a close button
- **Does:** the gear opens it as the full Settings page; a row with a body opens it as a sheet
- **Phone:** a full-screen page
- **Desktop:** a centred column at the layout measure
- **Leads to:**
  - [Display](#settingsdisplay-display)
  - [Performance group](#settingsperformance-performance-group)
  - [Health group](#settingshealth-health-group)
  - [Data structure group](#settingsdata-structure-data-structure-group)
  - [About](#settingsabout-about)

### `settings.display` Display

- **Root:** `data-surface`
- **Reach:** the Display group of Settings
- **Holds:**
  - Text size, Small, Default or Large
  - Theme, System, Light or Dark
- **Does:** each choice applies at once and is remembered on this device

### `settings.performance` Performance group

- **Root:** `data-surface`
- **Reach:** the Performance group of Settings
- **Holds:** Worker pools, with Defaults or how many sizes differ from them
- **Does:** opens the Worker pools sheet
- **States:** not confirmed in the group's value when the read failed
- **Leads to:** [Worker pools](#settingspools-page-worker-pools) (Worker pools)

### `settings.pools-page` Worker pools

- **Root:** `data-surface`
- **Reach:** Worker pools in Settings
- **Holds:**
  - a note that sizes save to `config/worker_pools.json` and apply at the next hub restart
  - one number field per pool (hot poll, heavy read, user action, backend lifecycle, backend ready), each with what it runs and its default
  - Save, the sheet's one primary; the close button leaves without saving
- **Does:**
  - Save writes every field at once; a size that is not a whole number from 1 to 64 is refused with the server's reason in a toast and nothing is written
  - a line says a restart is pending while a saved size differs from the one running
- **Why:** the pools are built when the hub starts, so a saved size cannot take effect sooner

### `settings.health` Health group

- **Root:** `data-surface`
- **Reach:** the Health group of Settings
- **Holds:** Health & install, with how many checks pass
- **Does:** opens the Health and install sheet
- **States:**
  - checking… until the first answer, and not confirmed when the read failed
  - a failing check shows its count in the attention tone
- **Leads to:** [Health and install](#settingshealth-page-health-and-install) (Health & install)

### `settings.health-page` Health and install

- **Root:** `data-surface`
- **Reach:** Health & install in Settings
- **Holds:**
  - one row per check with a status glyph, its label and its detail
  - a Fix button on its own line under the detail, on a row whose check is missing or failed
  - Fix all, only once a check has something to fix
  - Re-check
- **Does:**
  - Fix runs that one repair, toasts the result and re-checks
  - Fix all runs every repair in turn, toasts each failure by name and re-checks
  - Re-check runs the checks again instead of reading the last report
- **States:**
  - the buttons read "Running…" while a repair runs and are disabled
  - a failed Fix toasts the error and the button reads Retry
  - Checking… before the first answer, and a line saying so when the checks could not be read
- **Why:** one sheet holds both the checks and their repairs, so nothing needs a terminal
- **Leads to:** [Toast](#chrometoast-toast) (Fix, Fix all)

### `settings.data-structure` Data structure group

- **Root:** `data-surface`
- **Reach:** the Data structure group of Settings
- **Holds:** one row for the usage log: how many tables it has, or Unknown
- **Does:**
  - a tap opens that database's sheet
  - the database is read each time Settings opens, never on a poll
- **States:**
  - Checking… while an answer is awaited, when the row opens nothing
  - Unknown when the database could not be read, never an empty one
- **Leads to:** [Data structure sheet](#settingsdata-structure-sheet-data-structure-sheet) (a database row)

### `settings.data-structure-sheet` Data structure sheet

- **Root:** `data-surface`
- **Reach:** Settings › Data structure › a database
- **Holds:**
  - the tables as a list or a diagram of their links
  - one table with its neighbours, columns, links and indexes
  - Copy Mermaid, and Try again when the database could not be read
  - Done
- **Does:**
  - a tap on a table opens it with the tables it links to; the back arrow returns to all tables
  - Copy Mermaid copies the diagram as text, over plain http too, and says so in the sheet
  - structure only, never a row of data
- **States:**
  - a declared link is solid; one inferred from a column name is dashed and says so
  - a database that could not be read says why

### `settings.about` About

- **Root:** `data-surface`
- **Reach:** the About group of Settings
- **Holds:**
  - Build, the short git sha and the build time
  - Process, the hub's process id
  - Update automatically, a switch, off by default, with the hint "Pulls when the app starts"
- **Does:** the switch saves on the hub, and with it on the hub pulls a checkout that is only behind when it starts, then the startup toast offers Restart
- **States:**
  - the row stays hidden when the hub cannot be asked
  - a refused save leaves the switch where it was and the hint says why

## Keys and gestures

```mermaid
flowchart LR
  s39["Nav keys"]
```

### `keys.nav-arrows` Nav keys

- **Root:** none — key handling on the nav, with nothing drawn
- **Reach:** focus on a tab, then an arrow key, Home or End
- **Does:** the arrow keys move to the neighbouring tab (wrapping at the ends) and open it; Home and End jump to the first and last

## Link index

| From | Via | To |
|---|---|---|
| [Nav](#chromenav-nav) | Hub | [Hub tab](#hubscreen-hub-tab) |
| [Nav](#chromenav-nav) | Models | [Models tab](#modelsscreen-models-tab) |
| [Nav](#chromenav-nav) | Play | [Play tab](#playgroundscreen-play-tab) |
| [Tab header](#chromeheader-tab-header) | gear | [Settings page](#settingsdialog-settings-page) |
| [Sign-in sheet](#sharedlogin-sign-in-sheet) | Signed in. | [Toast](#chrometoast-toast) |
| [Hub tab](#hubscreen-hub-tab) | top card | [Serving glance](#hubglance-serving-glance) |
| [Hub tab](#hubscreen-hub-tab) | Activity | [Activity](#hubactivity-activity) |
| [Hub tab](#hubscreen-hub-tab) | Copilot usage | [Copilot usage](#hubcopilot-usage-copilot-usage) |
| [Activity](#hubactivity-activity) | info button | [Info sheet](#chromeinfo-sheet-info-sheet) |
| [Activity](#hubactivity-activity) | Filters & sort | [Activity filters](#hubfilters-sheet-activity-filters) |
| [Activity](#hubactivity-activity) | a row | [Request sheet](#hubrequest-sheet-request-sheet) |
| [Activity](#hubactivity-activity) | By model | [By model sheet](#hubby-model-sheet-by-model-sheet) |
| [Activity](#hubactivity-activity) | Server log | [Server log sheet](#hublog-sheet-server-log-sheet) |
| [Activity](#hubactivity-activity) | no requests | [No requests yet](#hubrequests-empty-no-requests-yet) |
| [Activity](#hubactivity-activity) | no errors | [No errors](#huberrors-empty-no-errors) |
| [No requests yet](#hubrequests-empty-no-requests-yet) | Send a test request | [Play tab](#playgroundscreen-play-tab) |
| [No errors](#huberrors-empty-no-errors) | Send a test request | [Play tab](#playgroundscreen-play-tab) |
| [Settings page](#settingsdialog-settings-page) |  | [Display](#settingsdisplay-display) |
| [Settings page](#settingsdialog-settings-page) |  | [Performance group](#settingsperformance-performance-group) |
| [Settings page](#settingsdialog-settings-page) |  | [Health group](#settingshealth-health-group) |
| [Settings page](#settingsdialog-settings-page) |  | [Data structure group](#settingsdata-structure-data-structure-group) |
| [Settings page](#settingsdialog-settings-page) |  | [About](#settingsabout-about) |
| [Performance group](#settingsperformance-performance-group) | Worker pools | [Worker pools](#settingspools-page-worker-pools) |
| [Health group](#settingshealth-health-group) | Health & install | [Health and install](#settingshealth-page-health-and-install) |
| [Health and install](#settingshealth-page-health-and-install) | Fix, Fix all | [Toast](#chrometoast-toast) |
| [Data structure group](#settingsdata-structure-data-structure-group) | a database row | [Data structure sheet](#settingsdata-structure-sheet-data-structure-sheet) |
| [Models tab](#modelsscreen-models-tab) | Models | [Models card](#modelslist-models-card) |
| [Models tab](#modelsscreen-models-tab) | Model decisions | [Model decisions](#modelsdecisions-model-decisions) |
| [Models card](#modelslist-models-card) | each backend | [Backend tile](#modelsrow-backend-tile) |
| [Models card](#modelslist-models-card) | nothing to show | [No models](#modelsempty-no-models) |
| [Backend tile](#modelsrow-backend-tile) | Force stop | [Confirm dialog](#chromeconfirm-dialog-confirm-dialog) |
| [Backend tile](#modelsrow-backend-tile) | Start, Stop, Ping | [Toast](#chrometoast-toast) |
| [Play tab](#playgroundscreen-play-tab) | Playground | [Playground](#playgroundtester-playground) |
| [Play tab](#playgroundscreen-play-tab) | Transcribe | [Transcribe](#playgroundtranscribe-transcribe) |
| [Playground](#playgroundtester-playground) | More options | [More options](#playgroundmore-options-more-options) |
| [Playground](#playgroundtester-playground) | validation or failure | [Toast](#chrometoast-toast) |
| [Transcribe](#playgroundtranscribe-transcribe) | Choose file | [File picker](#playgroundfile-picker-file-picker) |
