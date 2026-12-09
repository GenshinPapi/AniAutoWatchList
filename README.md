# AniAutoWatchList

AniAutoWatchList adds a local watchlist, episode tracker, and desktop GUI around `ani-cli`.

It keeps ani-cli's normal playback path intact. The patched ani-cli script only adds hook calls so the Python app can record launches, selected titles, listed episodes, playback starts, and playback finishes.

## Safety

This project does not bypass DRM, paywalls, or login systems, and does not use EverythingMoe or link-list sites as playback resolvers. Playback resolves against the same class of public source ani-cli already targets: hianime.at first, then megaplay.buzz, zokoanime.video, anizone.to and kaa.lt as fallbacks. AniList is used only for metadata and cover art.

## Features

- Local SQLite watchlist
- Dark Tkinter desktop GUI
- Trending, top airing, most popular, and release schedule tabs powered by AniList metadata
- AniList community ratings shown on a five-star scale across discovery, watchlist, and anime-detail views
- Status tabs: Watching, Completed, Dropped, On Hold, Plan to Watch
- Episode watched/unwatched tracking
- Continue button in the GUI for launching a selected episode through ani-cli
- Automatic playback failover across hianime.at, megaplay.buzz, zokoanime.video, anizone.to and kaa.lt, so one provider or video host going down does not stop playback
- Automatic repair of image-wrapped HLS segments that mpv, VLC, and ffmpeg otherwise refuse to play
- Automatic pairing of separate HLS audio tracks with the chosen video quality, so releases that ship their audio apart from the video do not play silent
- Startup update check against the GitHub `main` branch
- Global AniList title search with suggestions and card results
- Related seasons on anime detail pages
- Automatic released episode refresh from AllAnime when titles are added or opened
- Automatic duplicate cleanup for matching AniList titles and season-title aliases
- AniList metadata search and cover caching
- English-first display titles when metadata is available
- Notes per anime
- JSON, XML, and CSV export
- Automatic JSON and XML watchlist backups whenever the GUI closes
- SQLite backups and restore
- Duplicate detection and merge command
- Activity log and repair checks
- User-level install that does not overwrite system ani-cli

## Install

Linux Mint/Ubuntu dependencies:

```sh
sudo apt install git python3 python3-venv python3-tk curl fzf mpv openssl
```

Clone and install:

```sh
git clone https://github.com/GenshinPapi/AniAutoWatchList.git
cd AniAutoWatchList
scripts/install-user.sh
export PATH="$HOME/.local/bin:$PATH"
hash -r
ani-watch doctor
```

The installer creates a virtual environment at:

```text
~/.local/share/ani-watchlist/venv
```

It installs the Python package dependencies used by the GUI and bundled `ani-cli` fixes into that virtual environment.

It symlinks these commands into `~/.local/bin`:

```text
ani-cli
ani-watch
ani-watch-gui
ani-watch-hook
ani-watch-sync
```

The original system ani-cli is not overwritten.

## Launch

Run ani-cli normally:

```sh
ani-cli
```

Open the GUI:

```sh
ani-watch-gui
```

or:

```sh
ani-watch gui
```

The GUI does not need to be open for tracking to work.

By default, an episode is marked watched when the player exits successfully. Playback failures are recorded but do not mark episodes watched.

Tracking follows the show, not its title. AllAnime sometimes renames a show mid-season (Spare Me, Great
Lord! Season 3 became Master's Mercy 3), and matching on the title alone would then file the episodes
under a second, new watchlist entry. So every tracking event carries the AllAnime show id: an episode
started from the app is recorded on the entry you pressed Continue on, and each AllAnime show is
remembered against the entry it was tracked under, so `ani-cli` run by hand keeps finding the right
entry after a rename too. The title only decides for a show that has never been tracked before. When
the app upgrades its database it learns these links from your launch history. For the same reason the
player is titled with your watchlist's name for the show when the app launches it (also for everyone in
a watch party you host), and with AllAnime's name only when `ani-cli` is run by hand.

Playback resolves stream links through hianime.at first and falls back through megaplay.buzz, zokoanime.video, anizone.to and kaa.lt until one of them serves the episode. See [Playback providers](#playback-providers).

In the GUI detail page, select an episode and click **Continue** to choose **Sub** or **Dub**. The episode plays in the app's own player window (see [Player window](#player-window)); **Sub in terminal** and **Dub in terminal** keep the classic flow, which opens ani-cli and its menu in a terminal. Continue uses selected metadata to resolve the intended AllAnime show when it can do so confidently, then opens that show through ani-cli. If the metadata match is not confident enough, it falls back to the normal ani-cli title search. Dub launches use ani-cli's `--dub` option; if no dub is found for the selected episode, the GUI offers to search sub instead.

The anime detail page also includes a **Watch Party** menu. Hosting a watch party starts the selected episode, opens a host control window, and generates a share link. Guests can paste the link into **Watch Party > Join Watch Party** or run:

```sh
ani-watch party join URL
```

The watch party plays video inside its own window rather than in a separate player. Double-click the
video, or press F11, to fill the screen, and press Escape or double-click again to drop back into the
panel.

Two mpv settings make that embedding work, and both apply only to the embedded player:

- **An X11 GPU context.** mpv is embedded with `--wid`, which it only honours on X11, so on a Wayland
  session the player is pinned to `x11egl` (falling back to `x11vk` then `x11`) and runs through
  XWayland. Without the pin mpv reaches for its Wayland backend, silently ignores `--wid`, and opens a
  window of its own beside an empty video panel. X11 sessions are left to mpv's own choice.
- **mpv's own frame timing.** The embedded player runs with `--video-sync=audio` instead of the
  `--video-sync=display-resample` used elsewhere. A child window's presents are not synchronised with
  the compositor, and display sync times them against a refresh clock the compositor never agrees
  with, so the screen shows black blocks flickering through video that mpv itself renders correctly.
  It only shows while the window is not fullscreen, because a fullscreen surface is presented whole.

Setting `ANI_WATCH_MPV_EXTRA_ARGS` replaces both for every player, so an explicit choice always wins.
Set `ANI_WATCH_PARTY_DISABLE_EMBED=1` to keep the player in its own window instead.

Watch parties synchronize local playback control only; video is not rebroadcast. For friends outside your local network, AniAutoWatchList uses Cloudflare Tunnel through `cloudflared` to create a temporary public link. If `cloudflared` is not already installed, the app downloads a user-local copy into its app data directory. If the download or tunnel startup fails, the generated link is local-only and the host window shows the tunnel error.

To open the GUI automatically for a single ani-cli run:

```sh
ANI_WATCH_OPEN_GUI=1 ani-cli
```

To temporarily disable tracking hooks:

```sh
ANI_WATCH_DISABLE=1 ani-cli
```

## Data Locations

```text
Database: ~/.local/share/ani-watchlist/watchlist.sqlite3
Config:   ~/.config/ani-watchlist/config.toml
Covers:   ~/.cache/ani-watchlist/covers/
Thumbnails: ~/.cache/ani-watchlist/thumbnails/
Logs:     ~/.local/state/ani-watchlist/logs/
Auto JSON backup: <AniAutoWatchList checkout>/jsonbackup.json
Auto XML backup:  <AniAutoWatchList checkout>/xmlbackup.xml
```

Before an update changes the database's layout, the app saves a one-time copy of it next to the
original, for example `watchlist.sqlite3.before-schema-4.bak`. Updates only ever add to the database,
and an older version of the app still runs on an updated one, but if anything did go wrong you can close
the app and copy that file back over `watchlist.sqlite3` to return to exactly the state before the
update.

The thumbnails are card-sized copies of the covers, kept so the GUI scales each cover once instead of on every launch. They are rebuilt on demand, so the folder is safe to delete.

Every normal GUI exit atomically creates or replaces each automatic backup file, including an automatic close from the **Still watching?** idle prompt. The JSON file is the full-fidelity AniAutoWatchList recovery backup. The XML file uses the existing MAL-style portable export and includes every local title without delaying shutdown for network ID lookups. Use the manual XML export with refreshed MAL IDs when preparing a file specifically for MAL import. These generated files are ignored by Git so personal watch history is not committed accidentally.

## Commands

List and inspect:

```sh
ani-watch list
ani-watch list --status watching
ani-watch show "Anime Title"
ani-watch dashboard
ani-watch continue
ani-watch next "Anime Title"
ani-watch discover trending
ani-watch discover trending --refresh
ani-watch schedule
ani-watch schedule --refresh
```

Edit progress:

```sh
ani-watch mark "Anime Title" 12 --watched
ani-watch mark "Anime Title" 12 --unwatched
ani-watch status "Anime Title" completed
ani-watch add "Anime Title" --episodes "1,2,3"
ani-watch delete "Anime Title"
```

Metadata:

```sh
ani-watch metadata search "Anime Title"
ani-watch metadata set "Anime Title" --anilist-id 12345
ani-watch metadata refresh "Anime Title"
ani-watch refresh-metadata "Anime Title"
ani-watch-sync
```

Import, export, and backups:

```sh
ani-watch export --format json --output watchlist.json
ani-watch export --format xml --refresh-mal-ids --skip-missing-mal-ids --output watchlist.xml
ani-watch export --format csv --output watchlist.csv
ani-watch import watchlist.json
ani-watch import watchlist.xml --mode sync
ani-watch import watchlist.json --mode replace
ani-watch backup
ani-watch restore PATH
ani-watch import-history --search "Anime Title"
```

Maintenance:

```sh
ani-watch doctor
ani-watch doctor --no-network
ani-watch events "Anime Title"
ani-watch events --recent 20
ani-watch logs
ani-watch logs --tail
ani-watch duplicates
ani-watch merge "Title A" "Title B" --yes
ani-watch repair
ani-watch repair --yes
ani-watch config get tracking.mark_watched_after_seconds
ani-watch config set tracking.mark_watched_after_seconds 120
ani-watch install-desktop-entry
```

`tracking.mark_watched_after_seconds` defaults to `0`, which means any successful player exit marks the episode watched. Set it higher if you want a minimum watch time.

## GUI

The GUI includes:

- Trending tab
- Top Airing tab
- Most Popular tab
- Global search box in the top navigation with title suggestions
- Genre/tag filter for Most Popular
- Discovery tabs load 100 titles at a time and fetch the next batch as you page forward
- Long card titles can be scrolled inside the fixed-size cards
- 7-day release schedule tab, optionally limited to the shows on your watchlist
- Status tabs
- Cover grid
- Search/filter box
- Watchlist JSON/XML import and export
- Automatic local and cross-machine Google Drive JSON/XML synchronization, with cloud import
- One-click background metadata and cover refresh for every watchlist entry
- Anime detail page
- Related seasons and side stories on detail pages
- Episode checklist
- Automatic released episode list refresh from AllAnime
- Startup cleanup for duplicate watchlist rows that refer to the same anime
- Continue selected episode in the built-in player window, or through ani-cli in a terminal
- Notes editor
- Metadata refresh
- AniList match selection
- Recent activity panel

Type in the top search box to fetch AniList title suggestions. Press Enter to show matching titles as discovery-style cards with the same watchlist-status and AniList actions.

Each discovery, search-result, and related-title card shows AniList's weighted community score as a gold star rating on a five-point scale, replacing the less useful score/trend statistics. The same rating appears on watchlist cards and anime detail pages; unrated titles are identified clearly. Existing AniList-linked entries have missing ratings filled in with a small batched request when the Watchlist or a detail page is first opened.

Each discovery, search-result, and related-title card has a status menu for adding the anime directly to Watching, Completed, Dropped, On Hold, or Plan to Watch. When the title is already present, the menu shows its current status and can move it to another section without creating a duplicate. Clicking the card's cover, title, or metadata area opens the normal watchlist detail and episode view once that anime has been added; the status menu and AniList button remain independent actions.

The **Schedule** tab lists the coming week's episodes for every airing show AniList tracks. Tick **Only my
watchlist** in its header to show just the shows on your watchlist, under any status, so the week is not
crowded with titles you do not follow. Shows are recognised by their AniList link, or by title for an entry
that has never been linked. The choice is remembered between launches as `schedule.watchlist_only` in
`config.toml`.

### Player window

**Continue > Sub** and **Continue > Dub** play the episode inside the app, in the same kind of window a
watch party uses: mpv draws into the window, and the controls below the video drive it.

- **Prev** and **Next** step through the watchlist's episode list; **-10s** and **+10s** skip.
- The middle button is **Pause**/**Play** while an episode plays, **Retry** after a failure, and
  **Replay** once the episode has ended.
- **Fullscreen**, F11 or a double-click on the video fills the screen; Escape leaves it. Space and the
  arrow keys pause and skip while the window has focus, and mpv's own keys and on-screen controls work
  inside the video.
- The line under the title shows what ani-cli is doing (the provider it is trying, the one that served
  the episode, or the reason it failed) instead of hiding it in a terminal.

ani-cli still finds the stream and records progress through its usual hooks, so tracking is the same as
in the terminal: moving to another episode or closing the window quits mpv normally, which counts as a
finished viewing under the default `tracking.mark_watched_after_seconds = 0`. The detail page's
checkmarks refresh as soon as an episode ends. Continue on another episode reuses the open window, a
playing episode counts as activity for the **Still watching?** prompt, and quitting the app stops
playback first. Closing the window while ani-cli is still looking for a stream ends ani-cli and
everything it started.

On Wayland the window pins mpv to X11 the way the watch party does. Set
`ANI_WATCH_PLAYER_DISABLE_EMBED=1` to let mpv open a window of its own instead; the controls keep working
through mpv's IPC socket. ani-cli's output for the last episode is kept in
`~/.local/state/ani-watchlist/logs/player.log`.

Use **Refresh Metadata** on the Watchlist page after a JSON/XML import to update AniList details and cover art for every entry. The refresh runs in the background, displays progress, and reports titles that could not be linked confidently so they can be handled with the detail page's match selector.

### Google Drive backups

AniAutoWatchList always writes `jsonbackup.json` and `xmlbackup.xml` in the project directory when the GUI closes, including an automatic close after the **Still watching?** timeout. Once Google Drive is connected, the app synchronizes on launch, manual sync, and exit. It writes the local snapshots first, downloads and merges the existing cloud watchlist, regenerates both formats from the combined database, and only then creates or updates the Drive files. A cloud failure is recorded but does not remove or invalidate the local snapshots.

Google Drive access uses the private `appDataFolder` and the narrow `drive.appdata` OAuth scope. The backup files are hidden from the normal My Drive view and AniAutoWatchList cannot read or change the user's other Drive files. Use **Watchlist → Cloud → Sync with Google Drive Now** to synchronize immediately, view the latest status, or disconnect. Use **Watchlist → Import → Import JSON/XML from Google Drive** when an explicit replace or add-only recovery is preferable to automatic synchronization.

JSON is the canonical cross-machine source because it retains individual episodes, timestamps, metadata, and activity. XML is regenerated as the portable companion backup. Titles present on either machine are retained; newer per-entry fields such as status and notes win based on their update timestamps; watched episode state is combined conservatively so a stale machine cannot erase watched progress. This is a preservation-oriented backup sync, so deleting an entry or marking an episode unwatched on one machine does not remove a preserved cloud copy automatically.

For a release with the publisher's Google OAuth identity bundled, end-user setup is only:

1. Choose **Cloud → Connect Google Drive...**.
2. Sign in and approve AniAutoWatchList in the browser.

An initial synchronization runs immediately, automatic launch/exit synchronization is enabled, and Google's refresh token keeps later syncs signed in. After reinstalling or moving to another machine, connect the same Google account; the existing cloud list is pulled and merged before that machine can upload. A manual cloud import is no longer required for normal cross-machine recovery. End users do not need a Google Cloud project or an OAuth JSON file.

On every later GUI launch, AniAutoWatchList automatically verifies the saved authorization, refreshes an ordinary expired access token without opening the browser, and synchronizes the watchlist in the background. The Watchlist Cloud button shows the result:

- Green **Cloud ✓**: the Drive connection and automatic synchronization succeeded.
- Red **Cloud !**: no saved authorization exists or Google Drive could not be reached/authorized.
- Neutral **Cloud ...**: the background check is still running.

Use **Cloud → Test Google Drive Connection** to repeat the check immediately. Users normally sign in only once. Google can still require reconnection if the user revokes access, the refresh token is unused for six months, an account/administrator policy invalidates it, or another Google token-lifetime rule applies.

#### One-time publisher setup

Google requires every application that calls its APIs to have a registered OAuth identity. This cannot be created silently on an end user's behalf, but it is only a maintainer/release task:

1. Create separate development and production projects in [Google Cloud Console](https://console.cloud.google.com/), then enable the Google Drive API.
2. Configure Google Auth Platform branding and an External audience. Add maintainer accounts as test users in the development project.
3. Create an OAuth client with application type **Desktop app**.
4. For a production build, save its downloaded JSON as `src/ani_watchlist/_google_drive_oauth_client.json`. The packaging configuration includes that file automatically.
5. Move the production project to **In production** and complete Google's brand requirements. The `drive.appdata` scope is non-sensitive, so sensitive-scope verification is not required for this design.

Google explicitly treats an installed desktop application's client ID and client secret as an embedded app identity rather than a confidential secret. Never place a user's access token or refresh token in the package or repository. During development, when no built-in identity is present, the GUI exposes **Developer: Configure Google OAuth...** so a maintainer can select a local Desktop client JSON without changing the source tree.

Google's Testing publishing status limits authorizations to seven days, so it is unsuitable for the intended sign-in-once experience. User refresh tokens and optional local developer overrides are stored with user-only permissions under `~/.config/ani-watchlist/` (or the configured XDG config directory) and excluded from Git.

When a watchlist entry has an AniList match, the detail page shows related anime from AniList below the episode and activity panels. Sequels, prequels, parent entries, side stories, and spin-offs appear as discovery-style cards. Prequel, sequel, and parent links are followed across the relation chain so later seasons can appear even when AniList links them through an intermediate entry.

When an anime is added from discovery/search or opened from the watchlist, the GUI checks AllAnime for currently released sub episodes and upserts those episode rows. This keeps the watchlist progress count and detail episode list populated before launching playback.

Discovery and schedule data refresh from AniList at most once per local day on GUI startup, unless you press Refresh or use the CLI `--refresh` option. During AniList's current degraded 30-requests-per-minute period, AniAutoWatchList caps traffic at a conservative 20 requests per minute, spaces every request globally, honors retry/reset headers, and automatically slows further if AniList advertises a lower ceiling. Discovery initially fetches one 50-title page per card section; use the page control to load more on demand. On startup, the GUI also checks GitHub for a newer `main` branch commit and checks whether the AniAutoWatchList-bundled patched `ani-cli` has moved beyond the local installed copy. If an AniAutoWatchList update is available and you accept it, a terminal opens, pulls the latest code, reruns `scripts/install-user.sh`, and prompts you to relaunch the GUI.

## How ani-cli Is Patched

The bundled `ani-cli/ani-cli` script is based on upstream ani-cli. The local patch adds calls to `ani-watch-hook` at these points:

- launch
- title selected
- episodes listed
- playback started
- playback finished

Search still uses ani-cli's existing AllAnime API path. The patch requests the existing `englishName` field so search results can display English titles when available.

Playback is still handled by ani-cli and the configured player.

## Playback providers

Titles, episode lists, and every tracking hook come from ani-cli's existing AllAnime API path. Only the
stream links for an already selected title and episode are resolved by a playback provider.

They are tried in this order, and the first one that serves the episode plays it:

1. **hianime.at** — the primary provider.
2. **megaplay.buzz** — the player behind hianime's Vidstream-2 server, reached directly by MAL or AniList id.
3. **zokoanime.video** — the player behind hianime's HD-1 server, reached directly by MAL id.
4. **anizone.to** — an independent site with its own releases and video CDN.
5. **kaa.lt** (KickAssAnime) — a second independent site, streaming from krussdomi.com's CDN.

anidb.app, the original primary provider, was removed in November 2026 after three months offline, so
`ANI_CLI_ANIDB` no longer does anything.

hianime.at publishes no MAL or AniList ids, so it is the one provider found by name, and a name has to
match exactly: a search result counts only when its English name, or its romaji name ignoring word
breaks, is the one AllAnime gave. AllAnime's romaji name (the part in brackets) is tried as a second
search, which finds shows hianime files under romaji, such as Reincarnated as a Sword Season 2. When
neither name matches, hianime.at steps aside and megaplay.buzz finds the show by id. It used to take the
first search hit instead, which played the wrong anime whenever the names differed: after AllAnime
renamed Spare Me, Great Lord! Season 3 to Master's Mercy 3, it played Teasing Master Takagi-san 3.

The fallbacks exist because hianime.at has had outages of its own. When a provider fails, the terminal
prints why and retries the same title and episode on the next one:

```text
hianime.at playback failed: hianime.at did not return a matching anime. Trying megaplay.buzz...
megaplay.buzz Links Fetched
```

The fallbacks are chosen to fail independently:

- megaplay.buzz and zokoanime.video serve the same encodes as hianime.at, but without hianime.at's
  search, episode list, or server pages, and each streams from its own video hosts (a Cloudflare-fronted
  pool for MegaPlay, `hls.dramahot.top` for ZokoAnime). They cover hianime.at itself going down and
  either video host going down.
- anizone.to and kaa.lt each have their own releases on their own CDN, so they still play when the
  whole hianime family is down at once, and either one covers the other's gaps.
- None of them, hianime.at included, guesses the show from a loose search hit. megaplay.buzz, zokoanime.video and anizone.to
  are addressed by the MAL and AniList ids that AllAnime records for the exact show selected in ani-cli
  (anizone.to gets its AniDB titles for those ids from ani.zip). The ids are looked up once per show and
  kept in `~/.cache/ani-watchlist/allanime-show-ids.tsv`. kaa.lt publishes no ids, so a show there only
  counts when it carries AllAnime's own romaji or English title and first aired the same year.

If every provider fails, the error names each one separately. hianime.at and zokoanime.video also
distinguish an episode that is still being encoded from one they have no source for, so those cases no
longer read as a generic parse failure:

```text
hianime.at is still transcoding episode 1, try again in a few minutes
hianime.at has no sub source for episode 8
```

hianime.at serves subtitles as a separate WebVTT track rather than burning them into the video, so
AniAutoWatchList hands the English track to the player (`--sub-file` for mpv/IINA/Syncplay,
`:input-slave=` for VLC). Its playlists require a Referer header, so Android intents, `catt`, and the
iSH `vlc://` handler cannot play from it. Most titles offer 360p, 720p and 1080p, but some are encoded
at a single resolution, in which case `-q` falls back to best. The referer and subtitle track of
whichever provider served the episode are kept when you pick `change_quality` from the playback menu.

megaplay.buzz also ships subtitles as separate WebVTT files, on their own rotating hosts
(`*.mysubsplay.com`) rather than the video's. The player is handed that link after a quick check that
it answers with a subtitle file; a copy on the video host is used only if the subtitle host does not
answer. That video host no longer carries copies at all, so sending the player there, as earlier
versions did, played every megaplay.buzz episode without subtitles.

### Stream health check

A provider can hand out a stream whose video host is dead or refuses the player, which would otherwise
end the failover with a player that shows nothing. So once a provider resolves a stream, ani-cli fetches
the selected playlist and the first 4 KB of its first segment with the player's own headers (mpv's
`libmpv` user agent and the provider's referer and origin). If that fails, the provider's other qualities are
tried, then the next provider:

```text
megaplay.buzz Links Fetched
megaplay.buzz playback failed: the media host did not answer. Trying zokoanime.video...
```

The check costs well under a second per launch. If no provider passes it, the first stream that
resolved is played anyway, so the check can never leave playback worse off than handing that stream
straight to the player. A provider host that cannot be reached at all is given up on after about eight
seconds rather than retried. Set `ANI_CLI_STREAM_CHECK=0` to skip the check.

### Fallback provider notes

- **megaplay.buzz** refuses requests without its referer, so the player gets
  `--referrer=https://megaplay.buzz/`. Its sources endpoint returns the playlist AES-encrypted with the
  player's published key; if the key ever rotates, ani-cli reads the new one out of the player script.
  Segments carry image and script file extensions, so newer FFmpeg builds get
  `--demuxer-lavf-o-append=extension_picky=0`, and `--cache-secs=120` keeps mpv from reading ahead fast
  enough to trip the video hosts' rate limit. The TikTok-hosted variant it sometimes offers wraps every
  segment in an image the player cannot demux, so ani-cli asks for the plain CDN instead.
- **zokoanime.video** returns the same player config as hianime.at's HD-1 server, with the same English
  subtitle track and the same "still transcoding" and "no source" messages.
- **anizone.to** publishes each release as one master playlist carrying every dub as a separate audio
  track, which makes the player probe all of them before the first frame (up to a minute). ani-cli
  instead hands mpv a local playlist holding only the chosen quality and audio language, Japanese for sub
  and English for dub, which starts in a few seconds. Sub mode adds the full English subtitles; dub plays
  without them, and an episode without an English audio track fails over like a missing one. New
  episodes can reach anizone.to later than the other providers. Android intents, `catt`, iSH and
  `--debug` cannot open a local playlist, so they get the full master instead.
- **kaa.lt** publishes the same kind of multi-audio master and gets the same local playlist. A dub comes
  from its en-US release when there is one, else from the English track of the Japanese release. Its
  segment and subtitle hosts refuse any request that does not come from the player's origin, so mpv
  gets `--http-header-fields=Origin:https://krussdomi.com` as well as the referer.
- `-d` downloads from anizone.to and kaa.lt hand yt-dlp the provider's full master with the same headers
  and let it pick the audio language playback would use; subtitles keep their own `.ass`, `.srt` or
  `.vtt` extension.

### Separate audio tracks

Some releases keep their audio out of the video: the master playlist lists Japanese and English as
separate `EXT-X-MEDIA` audio renditions, and every quality variant is video only. Overgeared episodes
2-4 and The Laid-Off Cheat-Granting Mage on hianime.at are examples (see ani-cli issue #1960). Handing
the player just the chosen quality plays it in silence, while neighbouring episodes with muxed audio
play normally, so the failure looks random.

ani-cli keeps the rendition that matches the mode from the master: Japanese for sub and English for
dub, or the master's own default when the tracks carry no language. It then hands mpv a local playlist
that pairs the chosen quality with that track, the same way anizone.to and kaa.lt are played. Masters
whose audio is muxed into the video are left exactly as they were. Downloads hand yt-dlp the full master
and let it pick the same audio language. Android intents, `catt`, iSH and `--debug` cannot open a local
playlist, so they get the provider's full master instead, whose default track already matches the
server they came from.

### Image-wrapped segments

hianime.at ships a minority of its episodes with every `.ts` segment hidden behind a decoy PNG header.
Browsers play them because hls.js resynchronises on the transport-stream sync byte, but mpv, VLC and
ffmpeg probe the segment, decide it is a 1x1 image and refuse it — the symptom is one episode of a show
failing while its neighbours play.

AniAutoWatchList detects this after the quality is chosen. It reads the first few kilobytes of the first
segment, finds where the real transport stream begins, measures every segment, and writes a local copy
of the playlist whose entries carry an `#EXT-X-BYTERANGE` that starts past the decoy. The player is then
handed that local playlist:

```text
Segments hide behind a 252 byte image header, measuring them...
```

Detecting the wrapper costs one playlist request and one 4 KB range request, about 0.4 s per launch.
Measuring the segments costs a further `HEAD` sweep, roughly five seconds for a 24 minute episode, and
only happens for affected episodes. Unaffected streams are handed to the player exactly as before.
Anything unexpected — an unmeasurable segment, an encrypted or byte-ranged playlist, a fragmented-mp4
stream — leaves the original URL in place, so this can only ever add working episodes. Set
`ANI_CLI_HLS_FIX=0` to skip the check entirely.

Watch parties use the same launcher, so they get the repair too, including the embedded player, the
mpv IPC socket, and seek/pause synchronisation.

Local playlists live in `${TMPDIR:-/tmp}/ani-cli-hls.XXXXXX/stream.m3u8` and are swept on the next run
once they are a day old; they outlive the script because a detached player still needs them. mpv, IINA
and Syncplay additionally receive `--demuxer-lavf-o-append=protocol_whitelist=...`, because mpv drops
http from the nested protocol whitelist when the playlist itself is a local file. Downloads switch from
`yt-dlp` to `ffmpeg` for these episodes. Android intents, `catt`, iSH and `--debug` cannot use a local
playlist, so they keep the original URL.

These environment variables control provider selection:

```sh
ANI_CLI_HIANIME=0            # skip hianime.at
ANI_CLI_MEGAPLAY=0           # skip megaplay.buzz
ANI_CLI_ZOKOANIME=0          # skip zokoanime.video
ANI_CLI_ANIZONE=0            # skip anizone.to
ANI_CLI_KICKASSANIME=0       # skip kaa.lt
ANI_CLI_HIANIME_BASE=...     # point hianime.at at a different hianime domain
ANI_CLI_MEGAPLAY_BASE=...    # point megaplay.buzz at a mirror domain
ANI_CLI_ZOKOANIME_BASE=...   # point zokoanime.video at a mirror domain
ANI_CLI_KICKASSANIME_BASE=...  # point kaa.lt at a mirror domain
ANI_CLI_STREAM_CHECK=0       # hand the first resolved stream to the player without checking its host
ANI_CLI_HLS_FIX=0            # never rewrite a playlist, even when segments are image-wrapped
```

To try one provider on its own, switch the others off. For example, this plays episode 5 through
megaplay.buzz only:

```sh
ANI_CLI_HIANIME=0 ANI_CLI_ZOKOANIME=0 ANI_CLI_ANIZONE=0 ANI_CLI_KICKASSANIME=0 ani-cli -e 5 frieren
```

Do not use `ani-cli -U` against the `~/.local/bin/ani-cli` symlink installed by this project. The bundled script disables that direct upstream self-patcher so the hook integration, embedded-player mpv flags, and mp4 provider fixes are not overwritten. Update through AniAutoWatchList instead.

## Development

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -e '.[test]'
make test
make shellcheck
make package-check
```

`make shellcheck` skips if shellcheck is not installed.

## Uninstall

Remove the user-level command shims and virtual environment:

```sh
scripts/uninstall-user.sh
hash -r
command -v ani-cli
```

The watchlist database is preserved.

Remove app data too:

```sh
scripts/uninstall-user.sh --purge-data
```

Manual rollback for only ani-cli:

```sh
rm -f ~/.local/bin/ani-cli
hash -r
command -v ani-cli
```

After rollback, your shell should use the previous system ani-cli, usually `/usr/local/bin/ani-cli` or `/usr/bin/ani-cli`.

## License

GPL-3.0-or-later.

The bundled `ani-cli/ani-cli` script is derived from the upstream ani-cli project. See `NOTICE.md` and `ani-cli/LICENSE` for attribution and license details.
