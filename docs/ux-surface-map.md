<!-- Generated from docs/ux-surfaces.yaml by scripts/ux_surface_map.py. Do not edit: change the map and re-run. -->

# UX surface map: local-llm-hub-lite

Every surface a person can reach in this app, each under a stable id that its root element carries as `data-surface`. Each area has a diagram of how its surfaces connect; a rounded node is a surface in another area.

The admin SPA served at /admin/ is one page with three tabs, Hub, Models and Play, switched by the floating nav pill (a left rail from 1100 px on a fine pointer). A folded card is a native details disclosure, so Enter and Space on its summary open and close it; a sheet closes on its close button or Esc. Loopback callers are trusted and never see the sign-in sheet; a caller from another address sees it on the first 401. Settings has no tab of its own; the gear in every tab's header opens it. The text-size and theme choices are stored in the browser (localStorage), the open tab too, and the Models tab's Active · All scope. A ?token= query parameter on the page URL is stored as the bearer token and then stripped from the address bar.

Walked 2026-11-18 against build `03ee6f3`, at widths 390, 1280, themes light, dark.

## Areas

| Area | Surfaces |
|---|---|
| [Chrome](#chrome) | 10 |
| [Hub tab](#hub-tab) | 12 |
| [Models tab](#models-tab) | 11 |
| [Play tab](#play-tab) | 9 |
| [Settings](#settings) | 11 |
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
  s33(["Models tab · Models tab"])
  s44(["Play tab · Play tab"])
  s22(["Settings page · Settings"])
  s12(["Activity · Hub tab"])
  s20(["Machine health sheet · Hub tab"])
  s29(["Health and install · Settings"])
  s34(["Memory card · Models tab"])
  s37(["Model row · Models tab"])
  s38(["Model row menu · Models tab"])
  s39(["Model sheet · Models tab"])
  s46(["Chat · Play tab"])
  s0 -->|"Hub"| s10
  s0 -->|"Models"| s33
  s0 -->|"Play"| s44
  s1 -->|"gear"| s22
  s8 -->|"Signed in."| s2
  s12 -->|"info button"| s4
  s20 -->|"info button"| s4
  s29 -->|"Fix, Fix all"| s2
  s34 -->|"the info button"| s4
  s37 -->|"Start, Stop"| s2
  s38 -->|"Force stop"| s3
  s39 -->|"Force stop"| s3
  s46 -->|"validation or failure"| s2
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
- **Reach:** Force stop in an adopted or mismatched backend's row menu, sheet or detail pane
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
  s19["Machine health row"]
  s20["Machine health sheet"]
  s21["Copilot usage"]
  s0(["Nav · Chrome"])
  s4(["Info sheet · Chrome"])
  s44(["Play tab · Play tab"])
  s0 -->|"Hub"| s10
  s10 -->|"top card"| s11
  s10 -->|"Activity"| s12
  s10 -->|"Copilot usage"| s21
  s12 -->|"info button"| s4
  s12 -->|"Filters & sort"| s15
  s12 -->|"a row"| s16
  s12 -->|"By model"| s17
  s12 -->|"Server log"| s18
  s12 -->|"Machine health"| s19
  s12 -->|"no requests"| s13
  s12 -->|"no errors"| s14
  s13 -->|"Send a test request"| s44
  s14 -->|"Send a test request"| s44
  s19 -->|"the row"| s20
  s20 -->|"info button"| s4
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
  - By model, Server log and Machine health rows at the foot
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
  - [Machine health row](#hubhealth-row-machine-health-row) (Machine health)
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

### `hub.health-row` Machine health row

- **Root:** `data-surface`
- **Reach:** the last row at the foot of Activity
- **Holds:** the title Machine health and, under it, No pressure found or the verdict's reason
- **Does:**
  - read every 30 s while the Hub tab is shown
  - a verdict that is not fine also puts Machine under pressure or Machine needs action in the Hub header line
  - opens the Machine health sheet
- **States:**
  - the reason takes the attention tone for watch and the danger tone for act
  - when the read failed the row says the read failed and the header line says Health unknown
  - for about half a minute after a start, while a reading is still warming, the row says so and the header line stays quiet
- **Leads to:** [Machine health sheet](#hubhealth-sheet-machine-health-sheet) (the row)

### `hub.health-sheet` Machine health sheet

- **Root:** `data-surface`
- **Reach:** the Machine health row at the foot of Activity
- **Holds:**
  - the verdict (ok, watch, act or unknown), its reason, the suggested fix and when it was sampled, with an info button
  - every finding, when there is more than one
  - the ephemeral ports in use for TCP and UDP, the TCP time-wait count and the processes holding the most
  - the port-exhaustion events Windows logged in the last hour
  - free space on each fixed drive, toned when it is short
  - the five newest alerts, each with how it was delivered (sent, sending, not re-sent, no channel, send failed)
- **Does:** reads again when opened and repaints on every 30 s read while open
- **States:**
  - a reading that was not taken says why, never that it is fine
  - a failed read keeps the last answer under a not confirmed note with its time
- **Leads to:** [Info sheet](#chromeinfo-sheet-info-sheet) (info button)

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
  s33["Models tab"]
  s34["Memory card"]
  s35["This computer"]
  s36["Models list"]
  s37["Model row"]
  s38["Model row menu"]
  s39["Model sheet"]
  s40["Model detail pane"]
  s41["Model log"]
  s42["No models"]
  s43["Model decisions"]
  s0(["Nav · Chrome"])
  s4(["Info sheet · Chrome"])
  s2(["Toast · Chrome"])
  s3(["Confirm dialog · Chrome"])
  s0 -->|"Models"| s33
  s33 -->|"Memory"| s34
  s33 -->|"Models"| s36
  s33 -->|"a wide window"| s40
  s33 -->|"Model decisions"| s43
  s34 -->|"a row"| s35
  s34 -->|"the info button"| s4
  s35 -->|"a model row"| s39
  s36 -->|"each backend"| s37
  s36 -->|"nothing to show"| s42
  s37 -->|"the menu button"| s38
  s37 -->|"the row"| s39
  s37 -->|"Start, Stop"| s2
  s38 -->|"Model log"| s41
  s38 -->|"Force stop"| s3
  s39 -->|"Model log"| s41
  s39 -->|"Force stop"| s3
  s40 -->|"Model log"| s41
```

### `models.screen` Models tab

- **Root:** `data-surface`
- **Reach:** the Models tab
- **Holds:**
  - the header line, failed, mismatched or not confirmed backends, else how many are running
  - the Memory card, the Active · All scope, the Models list and Model decisions, folded
  - on a wide window, the detail pane beside them
- **Leads to:**
  - [Memory card](#modelsmemory-glance-memory-card) (Memory)
  - [Models list](#modelslist-models-list) (Models)
  - [Model detail pane](#modelsdetail-pane-model-detail-pane) (a wide window)
  - [Model decisions](#modelsdecisions-model-decisions) (Model decisions)

### `models.memory-glance` Memory card

- **Root:** `data-surface`
- **Reach:** the Models tab's first card under the header
- **Holds:**
  - an info button that explains models and memory
  - one row per GPU with its name, used and total memory and a meter, then one for RAM
  - a note under the rows when the reading is stale or could not be read
- **Does:**
  - reads the hub's resource reading when the tab opens and once after a Start, Stop or Force stop settles, with no timer
  - a row opens this computer's summary
- **States:**
  - before the first reading, a GPU row and a RAM row read not confirmed
  - the meter fills accent, attention past 75% and danger at 90%
  - a failed read after a good one keeps the figures and says when they were last updated
- **Why:** an unread meter is words, never an empty bar that would look like free memory
- **Leads to:**
  - [This computer](#modelshost-summary-this-computer) (a row)
  - [Info sheet](#chromeinfo-sheet-info-sheet) (the info button)

### `models.host-summary` This computer

- **Root:** `data-surface`
- **Reach:** a row in the Memory card, as a sheet on a phone or in the detail pane on a wide window
- **Holds:**
  - each GPU's and the RAM's used and total memory, and the declared footprint of the running models
  - Running now and Not running, one row per model with its backend and footprint
- **Does:** a model row opens that model's sheet or detail
- **Leads to:** [Model sheet](#modelsmodel-sheet-model-sheet) (a model row)

### `models.list` Models list

- **Root:** `data-surface`
- **Reach:** the Models tab, under the Active · All scope
- **Holds:** one row per enabled backend
- **Does:**
  - Active hides stopped backends, leaving loading, failed, adopted, mismatched, unknown and ready ones; All shows every row; the choice is remembered
  - refreshes every 5 s while the tab is open and repaints only what changed, so focus and an open menu survive
- **States:** Active is the default, so a hub with nothing running opens on the empty state
- **Leads to:**
  - [Model row](#modelsrow-model-row) (each backend)
  - [No models](#modelsempty-no-models) (nothing to show)

### `models.row` Model row

- **Root:** `data-surface`
- **Reach:** one per backend inside the Models list
- **Holds:**
  - an avatar for the kind, with the alive badge while it serves
  - the display name
  - a meta line with the backend, the port and the declared footprint
  - at most one chip, loading, adopted, mismatched, failed, unknown or on demand, on a second line where the meta line has no room for it
  - one verb, Stop for a process the hub started (loading, running or failed) and Start otherwise, and the menu button
- **Does:**
  - the row opens the model's sheet on a phone or its detail pane on a wide window
  - Start launches the backend, Stop ends it, each with a toast, and the Memory card is read again once it settles
- **States:**
  - Start is disabled with the reason as its tooltip for an adopted, mismatched or unknown backend
  - an alias row has no verb; its menu has Ping only
- **Why:** one visible verb keeps a row one line on a phone; every other action is in the menu
- **Leads to:**
  - [Model row menu](#modelsrow-menu-model-row-menu) (the menu button)
  - [Model sheet](#modelsmodel-sheet-model-sheet) (the row)
  - [Toast](#chrometoast-toast) (Start, Stop)

### `models.row-menu` Model row menu

- **Root:** `data-surface`
- **Reach:** the menu button on a model row
- **Holds:**
  - a header line with the startup policy, always on or on demand with its live word, and the roles the model serves
  - Ping, Model log for a backend the hub manages, and Force stop last, in danger, for one it did not start
- **Does:**
  - Ping probes the backend and toasts the status and latency
  - Model log opens the model's sheet or detail with the log tail
  - Force stop asks first, then kills whatever holds the port
- **States:** Ping is disabled while the backend does not answer
- **Leads to:**
  - [Model log](#modelsmodel-log-model-log) (Model log)
  - [Confirm dialog](#chromeconfirm-dialog-confirm-dialog) (Force stop)

### `models.model-sheet` Model sheet

- **Root:** `data-surface`
- **Reach:** a model row on a phone
- **Holds:**
  - the model's name and its chips
  - kind, the engine and runtime model of a Foundry Local row, port, status with its reason, the process id Force stop would end, aliases, footprint, startup policy and roles
  - Ping and Model log, then Force stop last for a backend the hub did not start
- **Does:**
  - the close button or Esc closes it
  - refreshes with the list while open, leaving an open log tail as it is
- **Leads to:**
  - [Model log](#modelsmodel-log-model-log) (Model log)
  - [Confirm dialog](#chromeconfirm-dialog-confirm-dialog) (Force stop)

### `models.detail-pane` Model detail pane

- **Root:** `data-surface`
- **Reach:** the Models tab on a window 1100 px wide or more with a fine pointer
- **Holds:**
  - the selected model's name and its worded Start or Stop, then the same body as the model sheet
  - or this computer's summary, when a Memory row was chosen
- **Does:** shows the first listed model until another row is chosen, and marks the chosen row
- **States:** with nothing listed it reads "Select a model."
- **Leads to:** [Model log](#modelsmodel-log-model-log) (Model log)

### `models.model-log` Model log

- **Root:** `data-surface`
- **Reach:** Model log in a model's menu, sheet or detail pane
- **Holds:** the last 200 lines of the backend's log, and Refresh
- **States:**
  - a backend that never started reads "No log yet — this backend has not started."
  - a failed read reads "Could not read the log."

### `models.empty` No models

- **Root:** `data-surface`
- **Reach:** inside the Models list when no row is visible
- **Holds:** a glyph and one line
- **States:**
  - an empty registry reads "No models enabled for this host — check config/models.yaml."
  - a scope that hides every row reads "No active models right now — choose All to see every model."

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
  s44["Play tab"]
  s45["Mode switch"]
  s46["Chat"]
  s47["Chat result"]
  s48["More options"]
  s49["Transcribe"]
  s50["No transcription model"]
  s51["Transcribe result"]
  s52["File picker"]
  s0(["Nav · Chrome"])
  s13(["No requests yet · Hub tab"])
  s14(["No errors · Hub tab"])
  s2(["Toast · Chrome"])
  s0 -->|"Play"| s44
  s13 -->|"Send a test request"| s44
  s14 -->|"Send a test request"| s44
  s44 -->|"the mode switch"| s45
  s45 -->|"Chat"| s46
  s45 -->|"Transcribe"| s49
  s46 -->|"More options"| s48
  s46 -->|"Send"| s47
  s46 -->|"validation or failure"| s2
  s49 -->|"Choose file"| s52
  s49 -->|"no transcription model"| s50
  s49 -->|"Transcribe"| s51
```

### `playground.screen` Play tab

- **Root:** `data-surface`
- **Reach:** the Play tab
- **Holds:** the mode switch, then the shown mode's composer and its result, side by side on a wide window and one under the other on a phone
- **Leads to:** [Mode switch](#playgroundmode-mode-switch) (the mode switch)

### `playground.mode` Mode switch

- **Root:** `data-surface`
- **Reach:** the top of the Play tab
- **Holds:** Chat and Transcribe, one pressed
- **Does:**
  - a mode shows its own composer and result and hides the other's; a request in flight keeps running and each mode keeps its last result
  - the header line names the mode and its model count, or "No chat model" or "No transcription model"
  - the last mode is remembered on this device
- **Leads to:**
  - [Chat](#playgroundchat-chat) (Chat)
  - [Transcribe](#playgroundtranscribe-transcribe) (Transcribe)

### `playground.chat` Chat

- **Root:** `data-surface`
- **Reach:** the Chat mode's composer
- **Holds:**
  - a model picker listing the chat backends
  - a Prompt field
  - More options
  - Send and Clear
- **Does:**
  - Send posts the prompt and shows the reply, its time and its token usage in the Chat result
  - Clear empties the reply, the usage and the time
- **States:** with no model or no prompt a toast says "Pick a model first." or "Prompt is empty." and nothing is sent
- **Leads to:**
  - [More options](#playgroundmore-options-more-options) (More options)
  - [Chat result](#playgroundchat-result-chat-result) (Send)
  - [Toast](#chrometoast-toast) (validation or failure)

### `playground.chat-result` Chat result

- **Root:** `data-surface`
- **Reach:** beside the Chat composer on a wide window, under it on a phone
- **Holds:** the round-trip time, the Reply and a Usage grid of input, output and cache tokens
- **States:**
  - before any reply it reads "Press Send and the reply shows here."
  - the reply reads "…" while waiting and "[status] message" on a failure

### `playground.more-options` More options

- **Root:** `data-surface`
- **Reach:** the folded More options row inside the Chat composer
- **Holds:**
  - a System field
  - the Max tokens presets 256, 512, 2048 and 8192, and a number field
- **Does:** a preset fills the number field, and typing in the field presses the matching preset, or none

### `playground.transcribe` Transcribe

- **Root:** `data-surface`
- **Reach:** the Transcribe mode's composer
- **Holds:**
  - Choose file and the chosen name
  - Transcribe, disabled until a file is chosen
- **Does:** Transcribe sends the audio through the hub and prints the text in the Transcribe result
- **Leads to:**
  - [File picker](#playgroundfile-picker-file-picker) (Choose file)
  - [No transcription model](#playgroundtranscribe-none-no-transcription-model) (no transcription model)
  - [Transcribe result](#playgroundtranscribe-result-transcribe-result) (Transcribe)

### `playground.transcribe-none` No transcription model

- **Root:** `data-surface`
- **Reach:** the Transcribe composer when no whisper model is enabled
- **Holds:** "No transcription model is configured on this hub." in place of the form

### `playground.transcribe-result` Transcribe result

- **Root:** `data-surface`
- **Reach:** beside the Transcribe composer on a wide window, under it on a phone
- **Holds:** the round-trip time, the Transcript and the model that served it
- **States:**
  - before any transcript it reads "Press Transcribe and the text shows here."
  - the transcript reads "…" while waiting and "[status] message" on a failure

### `playground.file-picker` File picker

- **Root:** none — the browser's own file chooser, which has no element
- **Reach:** Choose file in Transcribe
- **Does:** takes one audio file and shows its name beside the button

## Settings

The gear on every tab opens one full page. A row with a body opens it as a sheet over the page.

```mermaid
flowchart LR
  s22["Settings page"]
  s23["Display"]
  s24["Startup group"]
  s25["Models at startup"]
  s26["Performance group"]
  s27["Worker pools"]
  s28["Health group"]
  s29["Health and install"]
  s30["Data structure group"]
  s31["Data structure sheet"]
  s32["About"]
  s1(["Tab header · Chrome"])
  s2(["Toast · Chrome"])
  s1 -->|"gear"| s22
  s22 --> s23
  s22 --> s24
  s22 --> s26
  s22 --> s28
  s22 --> s30
  s22 --> s32
  s24 -->|"Models at startup"| s25
  s26 -->|"Worker pools"| s27
  s28 -->|"Health & install"| s29
  s29 -->|"Fix, Fix all"| s2
  s30 -->|"a database row"| s31
```

### `settings.dialog` Settings page

- **Root:** `data-surface`
- **Reach:** the gear in any tab's header
- **Holds:**
  - Display, Startup, Performance, Health, Data structure and About groups
  - a close button
- **Does:** the gear opens it as the full Settings page; a row with a body opens it as a sheet
- **Phone:** a full-screen page
- **Desktop:** a centred column at the layout measure
- **Leads to:**
  - [Display](#settingsdisplay-display)
  - [Startup group](#settingsstartup-startup-group)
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

### `settings.startup` Startup group

- **Root:** `data-surface`
- **Reach:** the Startup group of Settings
- **Holds:** Models at startup, with how many of the models this computer launches start with the hub
- **Does:** opens the Models at startup sheet
- **States:** not confirmed in the group's value when the read failed
- **Leads to:** [Models at startup](#settingsstartup-page-models-at-startup) (Models at startup)

### `settings.startup-page` Models at startup

- **Root:** `data-surface`
- **Reach:** Models at startup in Settings
- **Holds:**
  - a note that a flip is saved to config/models.local.yaml and applies the next time the hub starts
  - one switch per model this computer launches, on when it starts with the hub
- **Does:** a flip saves at once; the switch moves only once the save confirms, and a toast says it applies at the next start
- **States:** a failed save puts the switch back and shows the reason in a toast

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
  s53["Nav keys"]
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
| [Activity](#hubactivity-activity) | Machine health | [Machine health row](#hubhealth-row-machine-health-row) |
| [Activity](#hubactivity-activity) | no requests | [No requests yet](#hubrequests-empty-no-requests-yet) |
| [Activity](#hubactivity-activity) | no errors | [No errors](#huberrors-empty-no-errors) |
| [No requests yet](#hubrequests-empty-no-requests-yet) | Send a test request | [Play tab](#playgroundscreen-play-tab) |
| [No errors](#huberrors-empty-no-errors) | Send a test request | [Play tab](#playgroundscreen-play-tab) |
| [Machine health row](#hubhealth-row-machine-health-row) | the row | [Machine health sheet](#hubhealth-sheet-machine-health-sheet) |
| [Machine health sheet](#hubhealth-sheet-machine-health-sheet) | info button | [Info sheet](#chromeinfo-sheet-info-sheet) |
| [Settings page](#settingsdialog-settings-page) |  | [Display](#settingsdisplay-display) |
| [Settings page](#settingsdialog-settings-page) |  | [Startup group](#settingsstartup-startup-group) |
| [Settings page](#settingsdialog-settings-page) |  | [Performance group](#settingsperformance-performance-group) |
| [Settings page](#settingsdialog-settings-page) |  | [Health group](#settingshealth-health-group) |
| [Settings page](#settingsdialog-settings-page) |  | [Data structure group](#settingsdata-structure-data-structure-group) |
| [Settings page](#settingsdialog-settings-page) |  | [About](#settingsabout-about) |
| [Startup group](#settingsstartup-startup-group) | Models at startup | [Models at startup](#settingsstartup-page-models-at-startup) |
| [Performance group](#settingsperformance-performance-group) | Worker pools | [Worker pools](#settingspools-page-worker-pools) |
| [Health group](#settingshealth-health-group) | Health & install | [Health and install](#settingshealth-page-health-and-install) |
| [Health and install](#settingshealth-page-health-and-install) | Fix, Fix all | [Toast](#chrometoast-toast) |
| [Data structure group](#settingsdata-structure-data-structure-group) | a database row | [Data structure sheet](#settingsdata-structure-sheet-data-structure-sheet) |
| [Models tab](#modelsscreen-models-tab) | Memory | [Memory card](#modelsmemory-glance-memory-card) |
| [Models tab](#modelsscreen-models-tab) | Models | [Models list](#modelslist-models-list) |
| [Models tab](#modelsscreen-models-tab) | a wide window | [Model detail pane](#modelsdetail-pane-model-detail-pane) |
| [Models tab](#modelsscreen-models-tab) | Model decisions | [Model decisions](#modelsdecisions-model-decisions) |
| [Memory card](#modelsmemory-glance-memory-card) | a row | [This computer](#modelshost-summary-this-computer) |
| [Memory card](#modelsmemory-glance-memory-card) | the info button | [Info sheet](#chromeinfo-sheet-info-sheet) |
| [This computer](#modelshost-summary-this-computer) | a model row | [Model sheet](#modelsmodel-sheet-model-sheet) |
| [Models list](#modelslist-models-list) | each backend | [Model row](#modelsrow-model-row) |
| [Models list](#modelslist-models-list) | nothing to show | [No models](#modelsempty-no-models) |
| [Model row](#modelsrow-model-row) | the menu button | [Model row menu](#modelsrow-menu-model-row-menu) |
| [Model row](#modelsrow-model-row) | the row | [Model sheet](#modelsmodel-sheet-model-sheet) |
| [Model row](#modelsrow-model-row) | Start, Stop | [Toast](#chrometoast-toast) |
| [Model row menu](#modelsrow-menu-model-row-menu) | Model log | [Model log](#modelsmodel-log-model-log) |
| [Model row menu](#modelsrow-menu-model-row-menu) | Force stop | [Confirm dialog](#chromeconfirm-dialog-confirm-dialog) |
| [Model sheet](#modelsmodel-sheet-model-sheet) | Model log | [Model log](#modelsmodel-log-model-log) |
| [Model sheet](#modelsmodel-sheet-model-sheet) | Force stop | [Confirm dialog](#chromeconfirm-dialog-confirm-dialog) |
| [Model detail pane](#modelsdetail-pane-model-detail-pane) | Model log | [Model log](#modelsmodel-log-model-log) |
| [Play tab](#playgroundscreen-play-tab) | the mode switch | [Mode switch](#playgroundmode-mode-switch) |
| [Mode switch](#playgroundmode-mode-switch) | Chat | [Chat](#playgroundchat-chat) |
| [Mode switch](#playgroundmode-mode-switch) | Transcribe | [Transcribe](#playgroundtranscribe-transcribe) |
| [Chat](#playgroundchat-chat) | More options | [More options](#playgroundmore-options-more-options) |
| [Chat](#playgroundchat-chat) | Send | [Chat result](#playgroundchat-result-chat-result) |
| [Chat](#playgroundchat-chat) | validation or failure | [Toast](#chrometoast-toast) |
| [Transcribe](#playgroundtranscribe-transcribe) | Choose file | [File picker](#playgroundfile-picker-file-picker) |
| [Transcribe](#playgroundtranscribe-transcribe) | no transcription model | [No transcription model](#playgroundtranscribe-none-no-transcription-model) |
| [Transcribe](#playgroundtranscribe-transcribe) | Transcribe | [Transcribe result](#playgroundtranscribe-result-transcribe-result) |
