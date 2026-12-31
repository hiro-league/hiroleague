# Changelog

Every release of Hiro League, newest first: the core (its server and admin), the device app, and the kits and SDK apps are built with, each under its own heading. The deploy writes it when it releases this repo, in the layout of [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). A release marked [FAILED] never ran live; the fix is the next release.

## Hiro League 0.3.64 · build 66 - Thu, Dec 31, 2026, 1:08 PM

No user-facing changes.

## Hiro League 0.3.63 · build 65 - Wed, Dec 30, 2026, 4:00 AM

### Core

#### Added

- An app's question to an AI profile that runs on a Claude or ChatGPT plan can use that plan's own web search. Such a question has 10 minutes.

### Backend kit

#### Added

- `profiles.ask(..., web=True)` lets a plan's AI search the web for the answer. Any other kind of profile answers from what it knows.

## Hiro League 0.3.62 · build 64 - Tue, Dec 29, 2026, 10:50 PM

### UI kit

#### Fixed

- A page no longer stops loading after several full page loads or open tabs of one app: `$kit/live` closes its stream while the page is hidden or left. When the page shows again, `onNotices` runs whatever its types, and the page reloads what it missed.

### Channel SDK

#### Added

- `METHOD_PEOPLE_PHOTOS` (`people.photos`) gives an app approved to see people everyone's photo and its version. The picture itself is sent only where the version the app says it has is another one.

## Hiro League 0.3.61 · build 63 - Tue, Dec 29, 2026, 8:04 PM

### Core

#### Added

- Remember facts about people, in the agent's settings, says whether Hiro keeps new facts about a person. It is on until you switch it off, also where long-term memory is off.

#### Changed

- The settings Enable agent memory and Remember new facts after each reply are called Enable long-term memory and Save memories after each reply, and govern long-term memory only.

#### Fixed

- Skills, and what Hiro knows about a person, work while long-term memory is switched off.

## Hiro League 0.3.60 · build 62 - Mon, Dec 28, 2026, 12:21 AM

### Core

#### Added

- Reply to one message, or put an emoji on it, in Chats and on WhatsApp. Hiro can do the same with yours, and can answer with an emoji alone.
- Hiro replies with text, voice, both, one of the two at random, or the same as the message it answers. Choose it for everyone in Settings › Hiro, and for one person on the People page or in Chats' options.
- Voice profiles can use ElevenLabs, v4 Turbo and v4, with the voices of your own ElevenLabs account. Add your ElevenLabs key on the Providers page first.
- Voice profiles can use VoxCPM2, free on a PC at home, with voices you add from a short clip. Run audio.cpp on that PC and give its address under Local on the Providers page first.
- A voice profile can name another that speaks when it can't: its limit is reached, its letters have run out or its PC is off.
- A voice profile's whole prompt can be edited, with places for the style, the feeling and the action.
- Emojis in voice, in Settings › Hiro, says what Hiro's voice does with an emoji: nothing, one laugh, or whatever the voice makes of it.
- The first setup asks which voice Hiro speaks with, when a provider you added has one.
- Chats has an arrow that goes to the latest message.

#### Changed

- On WhatsApp, a reply in voice is a voice note alone, with any links sent as text beside it.
- A long reply is spoken sooner, since its voice is made in several pieces at once.
- When a reply has a feeling, the feeling takes the place of the voice profile's style. Keep in the prompt whatever should always be heard, such as an accent.

#### Removed

- The Get voice reply switch in Chats' options. Hiro replies with takes its place.
- The notice in Chats that a message was sent.

#### Fixed

- Subtitles under Hiro's face follow the voice that is playing.
- Hiro's voice no longer reads out links and formatting marks.

### Device app

#### Added

- Reply to one message, or put an emoji on it, and see Hiro's own replies and emojis on yours. The phone needs a new build of the app for this.
- A chat has a button that goes to the last message.

#### Removed

- The Voice replies switch in a chat's settings. How Hiro replies is chosen in the admin.

### Channel SDK

#### Added

- `EVENT_TYPE_MESSAGE_EMOJI` tells the core that a person put an emoji on a message or took it off, and `EVENT_TYPE_MESSAGE_EMOJIS` carries the emojis a message has now.
- `EVENT_CHANNEL_SENT_AS` gives the core the ids a channel gave a sent message, so a reply or an emoji finds it.
- `METADATA_REPLY_TO` in a message's routing metadata names the earlier message it replies to.
- `AUDIO_WORDS_BESIDE` in an audio item's metadata holds the words sent as text beside a voice note.

## Hiro League 0.3.59 · build 61 - Sun, Dec 27, 2026, 4:46 AM

No user-facing changes.

## Hiro League 0.3.58 · build 60 - Sun, Dec 27, 2026, 3:24 AM

### Core

#### Added

- Reminders keeps an answer for each day of a reminder: mark it done or missed on the page, for today or a day that passed, and take it back.
- Each reminder has an emoji that Hiro picks when he writes it, and you can change it in the reminder's Details. Reminders you already have show a bell until then.
- Each person can have a photo, set on the People page and shown beside their messages in Chats. Nobody has one yet: add them there.
- The Chats message box has an emoji picker.
- A provider's key shows its last four characters and whether the provider accepts it, checked when you add it and whenever you ask.

#### Changed

- Reminders opens on the day, with a week of days to move between, what is coming up, what you never answered, your routines and what is done. Filter it by person, place, importance or Hiro's own reminders.
- Chats gives the messages the whole page: Hiro's face and the chat's options are side panels, opened by their buttons.
- Voice messages are recorded inside the message box, and every voice message plays at the one speed you choose.
- Other people's chats are opened from the People page, and removing all of a person's messages is there too.
- Providers has a tab each for Cloud, Plan and Local, in tables you can sort.
- Lists and statuses across the admin update by themselves, so most Refresh buttons are gone.

#### Fixed

- Messages that mix Arabic and English read in the right direction, line by line.

## Hiro League 0.3.57 · build 59 - Sat, Dec 26, 2026, 4:55 PM

No user-facing changes.

## Hiro League 0.3.56 · build 58 - Sat, Dec 26, 2026, 5:12 AM

### Core

#### Added

- Settings has a Hiro tab, where its photo, name, description, instructions, backstory, chat and voice profiles and face are edited together.
- Transcription profiles in AI Models & Profiles hold the model that turns voice messages into text, the languages to expect and a daily limit. Pick one in Settings › General › Your voice transcription; the model, languages and limit you already use become the first profile.

#### Changed

- Settings has two new tabs, taken out of Agent. Features holds initiation, reminders and the limits on messages Hiro starts; Skills and tools holds what Hiro can use.
- Reading skills and looking things up are built in to Hiro and can no longer be switched off.
- Hiro has a new photo. A photo you picked yourself stays.

#### Removed

- The Characters page, and the places that ask which character to use, are hidden for now. Edit Hiro in Settings › Hiro.

#### Fixed

- Hiro no longer comes back to a reminder a day late when a message about it goes out while Hiro is planning its next look.
- Opening a searchable list, or picking from it, no longer moves the page.

### UI kit

#### Changed

- The memories table shows its Character filter and column only when the source's `characters` names more than one.

#### Fixed

- Opening `PickSelect`, or picking in it, no longer scrolls the page.

## Hiro League 0.3.55 · build 57 - Fri, Dec 25, 2026, 9:13 PM

### Core

#### Added

- `hiro extension sign-in <app> --as <account>` makes a one-time code that signs a program on this machine in to an app, with the rights of an account you add for programs; it is refused for an Owner and for anyone who signs in by themselves.

## Hiro League 0.3.54 · build 56 - Fri, Dec 25, 2026, 8:09 PM

### Core

#### Changed

- The Chat channels page is now Chats, and shows the messages alone.
- Chats and the small chat window open on your own chat, not on whichever one was used last.
- The chat list names the person each chat belongs to, and so does the question asked before clearing a chat.

#### Removed

- The Channels tab, where chats were added, renamed and deleted, is hidden for now. Chats that already exist stay in the chat list.

## Hiro League 0.3.53 · build 55 - Fri, Dec 25, 2026, 7:12 PM

### Core

#### Changed

- Saving a chat to long-term memory costs less: each save sends its own messages once instead of twice, with about 24 turns before them so Hiro still knows who "he" or "she" is.
- Searching long-term memory costs less while a chat keeps going: the search reads the same messages as the reply, so the model can reuse the last search.
- The help of "Turns per memory batch" says what the number means and what else a save sees.

## Hiro League 0.3.52 · build 54 - Fri, Dec 25, 2026, 5:22 AM

### Core

#### Added

- Claude reuses the unchanged part of what Hiro sends it, so replies and the moments Hiro decides whether to start a chat cost less. It applies only when a Claude model answers; other models work as before.
- "Wake frequency" can be set to 55 minutes. Under 1 hour, Claude can reuse the last wake, which costs less.
- The details of a step in Logs › Graph runs show how many tokens Claude kept for 5 minutes and for 1 hour, and costs count them at their own prices.

#### Changed

- While a chat keeps going, Hiro reads up to twice the number of messages set to be kept, then goes back to that number. After a pause of more than 5 minutes it starts again from that number.

## Hiro League 0.3.51 · build 53 - Fri, Dec 25, 2026, 5:11 AM [FAILED]

### Core

#### Added

- Claude reuses the unchanged part of what Hiro sends it, so replies and the moments Hiro decides whether to start a chat cost less. It applies only when a Claude model answers; other models work as before.
- "Wake frequency" can be set to 55 minutes. Under 1 hour, Claude can reuse the last wake, which costs less.
- The details of a step in Logs › Graph runs show how many tokens Claude kept for 5 minutes and for 1 hour, and costs count them at their own prices.

#### Changed

- While a chat keeps going, Hiro reads up to twice the number of messages set to be kept, then goes back to that number. After a pause of more than 5 minutes it starts again from that number.

## Hiro League 0.3.50 · build 52 - Fri, Dec 25, 2026, 4:16 AM

### Core

#### Added

- Settings › General › Voice messages has voice hints, which tell the voice message model what to expect: the languages spoken, the names Hiro knows, your own words and free text. It also shows exactly what the picked model is sent.
- Gemini Transcribe 1, Google's speech model, can be picked for voice messages. Pick the languages in the voice hints with it; it takes no free text.

#### Changed

- The names Hiro knows (its own, the people's and the apps') are now sent to the voice message model with each voice message. Tap a name in Settings › General › Voice messages to leave it out.
- The voice message model and its daily limit moved from Default models to Settings › General › Voice messages.
- Several reminders asked for in one message are saved at the same time, so Hiro answers sooner.
- A new installation saves memories every 8 turns instead of 3, for about 40% less per turn, and its memory search reads what Hiro knows about each person as well as single facts. An installation you already have keeps its saved settings.
- A new installation gives the memory graph AI profiles of its own that think at medium, lets most background jobs think at low, and searches memory with Gemini Helium when a Google key is set. "Restore default" on an AI profile uses these new settings too.

## Hiro League 0.3.49 · build 51 - Fri, Dec 25, 2026, 1:08 AM

### Core

#### Added

- An AI profile can warn the owner once 80% of its daily limit is used, on WhatsApp and as a warning in the admin. It is on for a new installation's chat profile; for any other profile, tick "Warn me when 80% of the daily limit is used" in its editor.
- The admin's chat shows a warning bar when something is wrong with Hiro, such as a channel that is down or an AI limit that is close.
- The admin's chat says "Hiro is having trouble answering, trying again" while Hiro retries an answer.

#### Changed

- Hiro answers sooner: searching its memory no longer waits for the face's reaction, and the reply is sent before its own feeling is picked.
- An AI profile's fallback now answers in every job of Hiro's, memory and reading pictures included, when the model fails, is too slow or has used its daily limit.
- System notices, such as a channel that went down, go to the owner's WhatsApp, starting with "System message:", and no longer appear as messages from Hiro in a chat.

#### Fixed

- Hiro no longer gives up after one empty answer from an AI model: it asks once more, then asks the profile's fallback.

### Device app

#### Added

- The owner sees a warning bar in the chat when something is wrong with Hiro, such as an AI limit that is close. It needs this version of the app and of Hiro League.

## Hiro League 0.3.48 · build 50 - Thu, Dec 24, 2026, 8:41 PM

### Core

#### Added

- AI Models & Profiles lists Gemini Helium, Google's successor to Gemini 4 Hydrogen, at the same price. Hydrogen stays in the list, and a profile you already have keeps its model until you change it.

## Hiro League 0.3.47 · build 49 - Thu, Dec 24, 2026, 7:40 PM

### Core

#### Added

- Settings › General › Logs has a switch, "Send AI traces to LangSmith", which sends each AI call's prompt, answer and steps to your own LangSmith account. It is off at first, asks for your key when you turn it on, and takes effect at once.

#### Changed

- `LANGSMITH_TRACING` and `LANGCHAIN_TRACING_V2` no longer turn LangSmith on: the switch in Settings does. If you sent traces that way, turn the switch on after the upgrade; a key already in the environment or in `hiro.env` is used.
- Removing an AI provider's key in the admin also removes it from `hiro.env` when Hiro runs as a service.

#### Fixed

- A key typed in the admin is kept when Hiro runs as a service: it is saved in the service's `hiro.env` and used at once. On a service installed before this release, the admin shows the one command to run first.

## Hiro League 0.3.46 · build 48 - Thu, Dec 24, 2026, 3:02 AM

### Core

#### Added

- AI Models & Profiles lists Claude Opus 5.6 and Claude Sonnet 5.6, at the same prices as 5.5. Neither can turn thinking off, so a profile set to off uses their lowest thinking level.

#### Changed

- Sonnet 5.6 is the model recommended for chat with Anthropic. A profile you already have keeps its model until you change it.

## Hiro League 0.3.45 · build 47 - Thu, Dec 24, 2026, 1:12 AM

### Core

#### Added

- Hiro searches the web and reads public pages when an answer needs it. Turn on agent tools in Settings › Agent › Tools to use it; no key is needed, and your own Tavily key there is optional.
- A link Hiro sends arrives with a card: a title, a line and a small picture, on WhatsApp and in the admin's chat.
- **Media** is a new skill: Hiro talks about films, shows, music and books, and remembers what each person liked.
- Settings › Agent has a Skills card, with a switch and the text of each skill. A skill switched off stops at once, and what it knows is kept.
- Settings › Agent has a Manners text: how Hiro behaves in a reply and in a conversation he starts.
- The admin's chat shows where Hiro took up a skill or left it, and why.

#### Changed

- Hiro leaves a skill when the person has lost interest in it or it has nothing left to do, and remembers where it stopped.
- The Memories page's About you tab is **User data**: what Hiro knows, skill by skill. A fact or a whole group can be moved to another skill, such as your films and shows to Media.
- Hiro has in front of him only what he knows for the skill in use, and looks up the rest, or the earlier part of the conversation, when he needs it.
- Memories hold real dates in place of "tomorrow" or "last week".
- News about something already over updates what Hiro remembers of it, in place of adding it again.
- A web search for a person with the Kid role uses only services with an adult filter, so without a Tavily key it may find nothing.
- What Hiro notes on his own to ask about later is no longer given to him with a time he could promise.
- A new install shows Hiro the last 25 messages of a conversation, and gives him a new character text. An install you already have keeps its own.
- Providers/Models is called **AI Models & Profiles**, and shows each provider's logo.
- The browser's tab reads the open page's name, then the app's.
- The dashboard's Apps card shows larger pictures, with a green or red dot for each app.

#### Fixed

- Hiro drops a question or an offer a person left unanswered, in his replies and in the conversations he starts.
- A reminder Hiro follows up reads what was said since it was sent before he asks about it, and its question is sent once.
- A reminder Hiro is to follow up always gets a time to look at it again.
- When a memory search finds nothing useful or can't run, Hiro is told so, in place of being given memories that don't fit.
- Reminders and messages Hiro starts show in the device app while it is connected.

### Device app

#### Added

- A link Hiro sends shows its card, and links open their page.

#### Fixed

- Reminders that were kept out of sight on the phone show in their chat after the update.

### UI kit

#### Added

- The kit names the browser's tab from the open page and the app; `otherPages` in `app.ts` names the pages that aren't in the menu.
- `PickSelect` and `FilterSelect` take a `mark` snippet, a small picture before each choice.

#### Changed

- **Breaking:** An app names its picture once, as `image` in `app.ts`, for the tab, the menu and the sign-in page. Move the one in `icon` there, and remove the app's own favicon and page titles.
- `new-app.mjs` no longer takes `--icon`.

### Channel SDK

#### Added

- The content type `link_card`: a link's title, line and picture, as a piece of a message's content.

## Hiro League 0.3.44 · build 46 - Wed, Dec 23, 2026, 9:28 PM

### Core

#### Changed

- **Server & Extensions** is one page with a tab for each; the old Server and Extensions addresses open their new place.
- The dashboard leads with your apps, with its other tiles under them on a wide screen.
- The steps to install Hiro as a service open from the workspace's row, in place of the Setup tab.
- The extensions list filters by one kind at a time, with Needs approval on or off beside it, and shows each extension's picture.
- The admin is called Hiro Core in its tab titles, its messages and the sign-in page.

#### Fixed

- The admin's pages fit a phone: a wide table scrolls in its own box, and every tab of a page can be reached.
- The settings on a phone are no longer covered by their tabs.
- The dashboard's Active Providers tile opens the Catalog's Providers tab.

### UI kit

#### Changed

- **Breaking:** Each menu group needs a `short`, the two letters shown for it when the menu is collapsed. Add one to each group in the app's `menu.ts`.

## Hiro League 0.3.43 · build 45 - Wed, Dec 23, 2026, 7:51 PM

### Core

#### Fixed

- Set up this device no longer says "This device is set up" when an antivirus such as Bitdefender blocked the https page: it now needs an answer from Hiro itself.

## Hiro League 0.3.42 · build 44 - Wed, Dec 23, 2026, 5:43 PM

### Core

#### Added

- A bar at the top of every admin page says when WhatsApp is down: since when, why and what helps, with a button to its settings. It shows to people who may open Extensions, and goes away once WhatsApp is back.
- The dashboard has a Needs attention card with what is wrong in the core, its apps and what NetHiro watches. It is hidden when nothing is wrong.
- Hiro tells the owner when a channel such as WhatsApp has been down for 10 minutes, and again when it is back, with from when until when.

#### Changed

- The notice about messages Hiro missed says from when until when he was off WhatsApp, after a long outage.
- The Extensions page shows a channel whose connection is down in red, with the reason and since when.

#### Fixed

- When WhatsApp refuses Hiro's version, its settings say that Hiro needs an update, instead of advising to pair again.
- A WhatsApp account that is linked but offline shows as "Not connected", no longer as "Not linked".

## Hiro League 0.3.41 · build 43 - Wed, Dec 23, 2026, 3:54 PM

### Core

#### Fixed

- WhatsApp connects again: WhatsApp had started refusing the version Hiro announced, and the channel showed "Connection error (client_outdated)".

## Hiro League 0.3.40 · build 42 - Wed, Dec 23, 2026, 12:22 AM

### Core

#### Added

- The Extensions page has a power button for each app Hiro installed itself. An app switched off stops, stays off through a restart, leaves the app grid, and its address says it is switched off.
- Hiro Core has a picture and an icon of its own.

#### Changed

- The app grid shows each app's own large picture with its name under it, in one fixed order. It marks the app you are in, and links to Extensions for people who may open that page.
- The dashboard's Apps card shows the same pictures and names.
- Each page's tabs are icons on its row in the admin's menu, and the top bar shows the name of the open page.
- The admin's menu is headed Hiro Core, and Help is a question mark at the bottom of the menu, beside light and dark.
- `hiro extension stop` keeps an app off until `hiro extension start`; before, a restart started it again.

#### Fixed

- On Windows, a running Hiro is no longer shown as stopped when the computer is out of memory.
- Stopping Hiro or its gateway says so when it couldn't be stopped, instead of saying it wasn't running.
- Removing Hiro keeps its data folder when its server couldn't be stopped first.

### Backend kit

#### Added

- `Extension(picture=...)` names the app's large picture, a PNG or WebP of at most 512 KB in the app's package. The app grid shows it with `site_title`; a missing or wrong file stops the app's start.
- The kit answers `/api/apps/{extension}/picture`, so an app's pages can show every app's picture.

### UI kit

#### Added

- `app-picture` draws an app's large picture, and `app-mark` its small icon beside its name. Both draw the "Unknown" picture for an app that has none.
- `app-shell` takes a `menuActions` snippet for an app's own buttons at the bottom of the menu, built with `menu-action`.

#### Changed

- A menu longer than the window shows a thin scroll bar, and its bottom area has a background of its own.
- `new-app.mjs` without `--icon` starts an app with the "Unknown" icon.

#### Removed

- `appIcon` and `APP_ICONS`: use `app-picture`, which needs no icon name.

### Channel SDK

#### Added

- `ExtensionInfo.picture` declares an app's picture by its hash, and `hiro_channel_sdk.pictures` reads and checks the image.

## Hiro League 0.3.39 · build 41 - Sun, Dec 20, 2026, 9:36 PM

### Core

#### Changed

- `hiro start` returns once Hiro answers, and says what Hiro said last when it stops before that.

#### Fixed

- The first start after an install or an upgrade is no longer reported as failed on a slow computer.
- Hiro no longer freezes for several seconds while it starts for the first time after an install or an upgrade.
- On Windows, stopping the Hiro service no longer fails now and then and starts Hiro again. A computer that already runs Hiro as a service gets this when `hiro service install` is run on it once more, as an administrator.

## Hiro League 0.3.38 · build 40 - Sun, Dec 20, 2026, 5:36 PM

### Core

#### Added

- Settings › General › Https lets the owner open every Hiro address at https too, with a certificate Hiro makes itself. It is off until the owner turns it on, and http goes on as it is either way.
- The "Set up this device" page walks through making a Windows PC, a Mac, an iPhone or an Android device trust Hiro's certificate, then checks that it worked. It needs no sign-in, so a phone can use it first.
- With https on, a device that is set up can record voice messages and copy text in the browser at Hiro's own addresses, which browsers refuse at http. Signing in, signing out and the links between apps stay at https on a page opened there.
- `hiro https status`, `on`, `off` and `remove` do the same from a terminal.

#### Changed

- The Chat channels page says when the address is why it can't record, and offers "Set up this device" while https is on.
- A Windows computer that installed Hiro's service before this release needs `hiro service install` once more, as an administrator, before https can be turned on: it opens port 443 to the home network.
- Removing Hiro says that the devices set up for https still trust its certificate, which is taken off each device by hand.

#### Fixed

- On Linux and the Mac, upgrading or removing Hiro no longer fails with "Permission denied" after `sudo hiro service install`.

### Device app

#### Added

- The web version connects to Hiro when its page is opened at https.

### Backend kit

#### Added

- An app built with this release follows the page it was opened from: its sign-in, its sign-out, its app switcher and its links to HiroLeague are at https on a page opened at https. An app built with an older release is opened and signed in to at http alone.
- `sign_in_url`, `sign_out_url` and `HiroLeagueLink.apps_for` take the browser's `request`, and `sessions.token_of`, `keep` and `drop` read, set and clear the session cookie for the way the page was opened.

### Channel SDK

#### Added

- `hiro_channel_sdk.addresses` writes a link the way the page it is for was opened: `same_way(url, request)`, `at_https(url)` and `over_https(request)`.
- `sites.list` takes `https: true` and answers the https addresses of the apps that can follow a person there.

## Hiro League 0.3.37 · build 39 - Sat, Dec 19, 2026, 10:46 PM

### Core

#### Changed

- The admin's Chat channels page plays by itself only the reply to a message sent from that open page. A reply to a message sent from WhatsApp, the phone or another browser, and a message Hiro sends by itself, show in the list in silence, with a play button.

#### Fixed

- Opening the Chat channels page no longer plays a voice reply that arrived earlier.
- A reply to a message sent from the Chat channels page keeps its voice when a WhatsApp reply arrives just before it.

## Hiro League 0.3.36 · build 38 - Fri, Dec 18, 2026, 5:51 PM

### Core

#### Added

- The admin's Chat channels page says under each message what Hiro felt and did: its reaction under the person's message, and the feeling, sign and action of its reply, with when the action plays. When nothing showed, it says why, for example that Hiro was too unsure or that the action is switched off. The message stats button shows and hides it with the tokens and cost.
- Settings › General › Hiro's face has a separate "Lowest probability kept" for signs and actions, at 20%.

#### Changed

- Hiro shows a feeling it is at least 10% sure of, instead of 20%, so its face reacts to more ordinary messages. A core that already has this setting saved keeps its value: lower "Lowest probability kept: feeling" in Settings › General › Hiro's face to get it.
- The switches for Hiro's feelings and actions are beside the voice reply and knowledge options of the message box, no longer on the face.
- Messages on the Chat channels page use the full width of the page.

#### Fixed

- Hiro's reaction to a message no longer gets lost when it reaches the Chat channels page before the reply's token counts.

## Hiro League 0.3.35 · build 37 - Fri, Dec 18, 2026, 4:30 PM

### Core

#### Added

- When a decision model picks Hiro's feeling, it also picks the sign on the strip above the face and the action that goes with the reply (laughing, crying, singing and the others); until now only Hiro naming its own feeling brought them. Both stay as rare as Settings › General › Hiro's face says.

#### Changed

- Falling asleep and playing dead always come after Hiro's words, never while it talks.

## Hiro League 0.3.34 · build 36 - Fri, Dec 18, 2026, 3:38 PM

### Core

#### Added

- On the admin's chat page, Hiro's face reacts to your message while Hiro thinks of its answer, then shows the feeling the reply carries. The reaction needs a decision profile chosen in Settings › General › Hiro's face; without one, the face only thinks.
- Hiro's face can cry, sing, whistle, fall asleep, wake up and play dead, as it can laugh. Reactions and replies share the setting **Action at most one message in**, so these stay rare.
- A **Reaction and reply** menu on the chat page's face card turns the feeling and the action on or off, for the reaction and for the reply. The same four switches are in Settings › General › Hiro's face.

#### Changed

- The decision model that picks Hiro's feeling reads who Hiro is, who it talks to and the chat's last ten messages, so a short "yes" or "ok" is read in its conversation.
- The reply's feeling shows when its words arrive, not when its voice starts, and can differ from how your message first struck Hiro.
- An action in a reply plays during or after its words; what comes before them is the reaction's.

#### Fixed

- The face on the chat page shows all 35 of Hiro's feelings: all but six showed as a neutral face.

## Hiro League 0.3.33 · build 35 - Fri, Dec 18, 2026, 3:49 AM

### Core

#### Added

- Hiro's face laughs when Hiro says something funny: its eyes turn to arcs, its mouth opens on each "ha", its head bounces and the strip shows HA HA HA, before, during or after the words. Laughing shows only while Hiro names its own feeling (Settings › General › Hiro's face).
- **Settings › General › Hiro's face › Action at most one message in:** how rare a laugh is in a chat; with 6, at most one message in six has one, and never two in a row.
- **Settings › General › Hiro's face › WhatsApp face from strength** (an advanced setting): how strong Hiro's feeling must be for a picture of its face to follow a WhatsApp message; 0.7 by default.

#### Changed

- The server downloads the browser that draws Hiro's face for WhatsApp by itself, once, at its start where WhatsApp is on (about 140 MB). On Linux, `sudo hiro service install` also installs the system libraries that browser needs.

#### Fixed

- Hiro's face now follows WhatsApp messages with a strong feeling: none had gone, since the level was above what feelings reach and the browser that draws the face was never installed.
- When Hiro's face can't go on WhatsApp, the server's log says why: the browser not downloaded yet, or system libraries missing.

## Hiro League 0.3.32 · build 34 - Wed, Dec 16, 2026, 3:42 PM

### Core

#### Added

- Hiro's face shows a sign on the strip above its head when one fits what Hiro says: NO, NO, NO, a thumbs up, a beating heart, WOW!, HA HA HA or HMM... It rolls in as the message starts, moves for a few seconds, then rolls back. Signs show only while Hiro names its own feeling (Settings › General › Hiro's face).
- **Settings › General › Hiro's face › Strip sign at most one message in:** how rare the strip's sign is in a chat; with 4, at most one message in four has one, and never two in a row.

## Hiro League 0.3.31 · build 33 - Wed, Dec 16, 2026, 1:30 PM

### Core

#### Added

- Hiro's feeling can be picked by a decision model from the words Hiro wrote, as well as named by Hiro while it writes. **Settings › General › Hiro's face** chooses the way (Hiro names it, by default), the decision profile, the time limit, and the lowest probability kept.
- Decision models are a new kind in **Providers/Models**: OpenAI's GPT-6 Luna, Google's Gemini Decision 1 and 2, Cloudflare's Clef models, OpenRouter's decision models (four of them free), and Ollama's on a home server. **Profiles › Decision profiles** holds the profiles that use them, and AI usage counts their calls.
- OpenRouter is a provider, and Cloudflare can be added on the **Providers** page.
- Hiro can feel 35 feelings, from calm and playful to worried and heartbroken; it named only happy and concerned before.

#### Changed

- Hiro's face draws each feeling with its own eyes, brows, pupil, mouth, head movement, light and timing; the 29 new feelings are first drafts.

## Hiro League 0.3.30 · build 32 - Tue, Dec 15, 2026, 7:36 PM

### Core

#### Added

- Hiro has feelings. With **Emotions enabled** on for a character (Characters), what Hiro says carries one of three feelings, neutral, happy or concerned, with how strong it is, and the admin's face shows it.
- The admin's face says Hiro's replies: subtitles under the head with each word lit as it is said, a mouth that follows the words in any language, and the reply's voice when it has one. Its top strip says Thinking and Talking.
- In WhatsApp, a picture of Hiro's face follows a message of his that carries a strong feeling; the same face isn't sent to a chat twice within an hour. It needs Playwright's browser on the server, downloaded once with `playwright install --only-shell chromium`: without it no face is sent, and the log says so once.

#### Changed

- At rest the face keeps a little of its last feeling and glows dimmer, and its bar hides while the mouse is away.

#### Fixed

- Copy buttons in the admin work when it is opened at its plain http address (`http://hiro.local`), where they failed: pairing messages, install commands, a log's details and a story's id among them.

### UI kit

#### Added

- `toClipboard(text)` in `$kit/ui/copy` copies text on a plain http page too, where the browser gives no `navigator.clipboard`, and rejects when the browser refuses. Use it in place of `navigator.clipboard.writeText`.

#### Fixed

- The Logs pages' Copy buttons (a log line, an AI request's prompt) work on a plain http page.

## Hiro League 0.3.29 · build 31 - Sun, Dec 13, 2026, 10:06 PM

### Core

#### Added

- The admin shows Hiro's animated face as a mockup, marked with a Mockup badge: it floats over every page, docks at the top of the chat window or on the chat page, or shrinks to an icon in the top bar. It reacts to the mouse and doesn't follow a real conversation yet.
- Settings has a choice of renderer for the face, WebGPU or WebGL, kept in the browser.

#### Changed

- Asked what someone else in the house told him, Hiro says that it is theirs to tell: what each person tells him stays with that person.
- While a conversation is using a skill, each reply is told which one, so Hiro carries on with it until the person takes the conversation elsewhere.
- The reply instructions' "Answering" section is named "Replying". Reply instructions an owner edited keep their own text: rename its "## Answering" heading to "## Replying" in Settings › Agent to keep the time and the skill in use under it; otherwise both are added at the end of the text.
- Memory extraction counts Hiro as having spoken of a thing only when he took it up with the person (asked about it, offered something for it, talked it through), no longer for a word in passing. The days under "You spoke of it" then show what Hiro has really taken up.

## Hiro League 0.3.28 · build 30 - Sun, Dec 13, 2026, 8:33 PM

### Core

#### Added

- Hiro can start a conversation by himself: about once an hour he decides, for each person switched on, whether to write one message or stay quiet. The owner is switched on and everyone else off until the owner chooses, in Settings › Reminders and limits › Initiation; the whole feature is the Initiation switch in Settings › General › Features.
- Hiro remembers what he learned about each person (About you) and what is on their mind (Short-term), written after each conversation by memory extraction; every reply and every first message is shown them.
- The Memories page has About you, Short-term and Skills tabs: the owner reads what Hiro knows about a person, per character, and corrects or removes a fact or an item.
- Hiro follows guidance written as skills. The first, About you, has him ask one thing about the person at a good moment and never ask the same question twice.
- The Character page has the character's text on how it starts a conversation.
- The Events page is named Conversation journeys: it shows each wake and its decision, each memory extraction run, and a span of days with Today, Yesterday, 7 days and 30 days shortcuts.
- Settings › Agent has a Default profile: a background job with no profile of its own runs on it.
- Settings › Agent › Agent memory has Turns per memory extraction, Short-term memory size and how many days an ended item is kept.
- `hiro people update --hiro-writes-first` switches a person on or off for Hiro's first messages.
- The model catalog lists Gemini 4 Carbon, Neon and Hydrogen.

#### Changed

- Hiro's replies follow new instructions with a Manners section, know how long since the person last wrote, and try not to bring up the same thing twice in one conversation.
- Hiro's chat thinks at High by default. An existing "Hiro's chat" profile keeps its own setting: set its Thinking to High to get it.
- Background jobs that borrowed Hiro's chat model now run on the Default profile, which the upgrade makes from Hiro's chat profile; a job whose settings would change gets a profile of its own, so nothing runs differently.
- Setup finishes with a chat model alone; without a memory model, long-term memory stays off.

#### Removed

- Gemini 4 Argon leaves the model catalog: Google no longer serves it.

#### Fixed

- Reminders save when the reminder agent runs on Claude, instead of being refused with "Schema is too complex".
- On a slow Windows PC, the install's "Front door up" step no longer runs out of time while Hiro is still starting.
- `sudo hiro service install` no longer advises removing a hand-written sudo file whose lines it doesn't cover.

## Hiro League 0.3.27 · build 29 - Sun, Dec 13, 2026, 8:04 PM [FAILED]

### Core

#### Added

- Hiro can start a conversation by himself: about once an hour he decides, for each person switched on, whether to write one message or stay quiet. The owner is switched on and everyone else off until the owner chooses, in Settings › Reminders and limits › Initiation; the whole feature is the Initiation switch in Settings › General › Features.
- Hiro remembers what he learned about each person (About you) and what is on their mind (Short-term), written after each conversation by memory extraction; every reply and every first message is shown them.
- The Memories page has About you, Short-term and Skills tabs: the owner reads what Hiro knows about a person, per character, and corrects or removes a fact or an item.
- Hiro follows guidance written as skills. The first, About you, has him ask one thing about the person at a good moment and never ask the same question twice.
- The Character page has the character's text on how it starts a conversation.
- The Events page is named Conversation journeys: it shows each wake and its decision, each memory extraction run, and a span of days with Today, Yesterday, 7 days and 30 days shortcuts.
- Settings › Agent has a Default profile: a background job with no profile of its own runs on it.
- Settings › Agent › Agent memory has Turns per memory extraction, Short-term memory size and how many days an ended item is kept.
- `hiro people update --hiro-writes-first` switches a person on or off for Hiro's first messages.
- The model catalog lists Gemini 4 Carbon, Neon and Hydrogen.

#### Changed

- Hiro's replies follow new instructions with a Manners section, know how long since the person last wrote, and try not to bring up the same thing twice in one conversation.
- Hiro's chat thinks at High by default. An existing "Hiro's chat" profile keeps its own setting: set its Thinking to High to get it.
- Background jobs that borrowed Hiro's chat model now run on the Default profile, which the upgrade makes from Hiro's chat profile; a job whose settings would change gets a profile of its own, so nothing runs differently.
- Setup finishes with a chat model alone; without a memory model, long-term memory stays off.

#### Removed

- Gemini 4 Argon leaves the model catalog: Google no longer serves it.

#### Fixed

- Reminders save when the reminder agent runs on Claude, instead of being refused with "Schema is too complex".
- On a slow Windows PC, the install's "Front door up" step no longer runs out of time while Hiro is still starting.
- `sudo hiro service install` no longer advises removing a hand-written sudo file whose lines it doesn't cover.

## Hiro League 0.3.26 · build 28 - Fri, Dec 11, 2026, 3:25 AM

### Core

#### Added

- The admin's Background work page shows "Running now" above the jobs: each of Hiro's answers, each app's AI ask and each voice in progress, with who runs it and since when.
- The Restart dialog lists what the core runs now. With work running it offers "Wait and restart" or "Restart now".
- `hiro stop`, `hiro restart` and `hiro upgrade` take `--wait` and `--now`. At a terminal, with work running, they show it and ask which.
- A channel or the gateway that stops answering is started again by itself, after 60 seconds by default. A core whose main loop is stuck is started again under its service, after 10 minutes by default. Both times are settings on Preferences › General, in the Channels card. On Linux run `sudo hiro service install` once, so the service also restarts a core that froze completely.
- The password dialog has "Sign them out of their other browsers and apps", ticked by default.
- The Permissions list names each method an app may ask of another app, each with its own switch. An approval given for the whole app carries over to its methods.

#### Changed

- A stop or a restart waits for the running work to finish, and refuses new long work meanwhile; under the service it waits 35 seconds at most. A message that arrives during a stop is reported as missed at the next start.
- The core's parts stop one after the other, Hiro and the chat first and the control port last. A part that doesn't stop in its time is named, and the rest stop all the same.
- Removing a person ends their admin sessions, their app sign-ins and their phones at once. Removing a phone ends that phone. Removing an app ends the sign-ins made through it.
- An app that asks another app for a person signed in is answered by that person's rights in the asked app.
- The `hiro` command and the control port act as the owner at this machine, and every other way in is held to its person's rights by one check.
- A `hiro -W <workspace>` command writes its log in that workspace's folder.
- The deploy's list says what the live core runs before it restarts it.

#### Removed

- The admin's workspace picker is gone: an admin acts on its own core's workspace only. Open the other workspace's own admin to change it; starting or stopping another workspace's core stays, for the owner.

#### Fixed

- A core no longer writes into another workspace's data when a command or a terminal names a different workspace: it refuses, in words.
- `hiro stop` and `hiro restart` no longer cut an AI review or a memory save 10 seconds after asking.
- The runner, the AI background work and the metrics start again by themselves when they end on an error.

#### Security

- A call that names no caller is refused, instead of running as the owner.
- A new password signs the person out of their other browsers and of the apps, unless the box is cleared.

### Backend kit

#### Added

- `ask(APPS_ASK, ..., methods=[...])` declares an ask of another app per method, and `required=False` lets the app run without it. `link.ask(..., signed_in=<proof>)` asks for the person signed in; the asked app's handler gets them as `_for_person`.
- `sign_in.held`: after each family update the kit asks the core which of its sessions' proofs still hold, and signs out the rest.
- An AI ask may carry `about` (a commit, an exam's title): the core shows it in its Running now list.

#### Changed

- AI asks, AI chats, voices and search are asked again by themselves while the core restarts or is away, within the ask's own time; past it they raise Busy. An ask cut while the core answered raises "stopped while it answered" and is never sent twice.
- The fake core for tests is "never welcomed" unless a test says so.

### Channel SDK

#### Added

- `AppAsk` has `methods`.
- A request that fails on a dropped link says whether it was sent, and the client says whether the core welcomed it.

## Hiro League 0.3.25 · build 27 - Fri, Dec 11, 2026, 3:14 AM [FAILED]

### Core

#### Added

- The admin's Background work page shows "Running now" above the jobs: each of Hiro's answers, each app's AI ask and each voice in progress, with who runs it and since when.
- The Restart dialog lists what the core runs now. With work running it offers "Wait and restart" or "Restart now".
- `hiro stop`, `hiro restart` and `hiro upgrade` take `--wait` and `--now`. At a terminal, with work running, they show it and ask which.
- A channel or the gateway that stops answering is started again by itself, after 60 seconds by default. A core whose main loop is stuck is started again under its service, after 10 minutes by default. Both times are settings on Preferences › General, in the Channels card. On Linux run `sudo hiro service install` once, so the service also restarts a core that froze completely.
- The password dialog has "Sign them out of their other browsers and apps", ticked by default.
- The Permissions list names each method an app may ask of another app, each with its own switch. An approval given for the whole app carries over to its methods.

#### Changed

- A stop or a restart waits for the running work to finish, and refuses new long work meanwhile; under the service it waits 35 seconds at most. A message that arrives during a stop is reported as missed at the next start.
- The core's parts stop one after the other, Hiro and the chat first and the control port last. A part that doesn't stop in its time is named, and the rest stop all the same.
- Removing a person ends their admin sessions, their app sign-ins and their phones at once. Removing a phone ends that phone. Removing an app ends the sign-ins made through it.
- An app that asks another app for a person signed in is answered by that person's rights in the asked app.
- The `hiro` command and the control port act as the owner at this machine, and every other way in is held to its person's rights by one check.
- A `hiro -W <workspace>` command writes its log in that workspace's folder.
- The deploy's list says what the live core runs before it restarts it.

#### Removed

- The admin's workspace picker is gone: an admin acts on its own core's workspace only. Open the other workspace's own admin to change it; starting or stopping another workspace's core stays, for the owner.

#### Fixed

- A core no longer writes into another workspace's data when a command or a terminal names a different workspace: it refuses, in words.
- `hiro stop` and `hiro restart` no longer cut an AI review or a memory save 10 seconds after asking.
- The runner, the AI background work and the metrics start again by themselves when they end on an error.

#### Security

- A call that names no caller is refused, instead of running as the owner.
- A new password signs the person out of their other browsers and of the apps, unless the box is cleared.

### Backend kit

#### Added

- `ask(APPS_ASK, ..., methods=[...])` declares an ask of another app per method, and `required=False` lets the app run without it. `link.ask(..., signed_in=<proof>)` asks for the person signed in; the asked app's handler gets them as `_for_person`.
- `sign_in.held`: after each family update the kit asks the core which of its sessions' proofs still hold, and signs out the rest.
- An AI ask may carry `about` (a commit, an exam's title): the core shows it in its Running now list.

#### Changed

- AI asks, AI chats, voices and search are asked again by themselves while the core restarts or is away, within the ask's own time; past it they raise Busy. An ask cut while the core answered raises "stopped while it answered" and is never sent twice.
- The fake core for tests is "never welcomed" unless a test says so.

### Channel SDK

#### Added

- `AppAsk` has `methods`.
- A request that fails on a dropped link says whether it was sent, and the client says whether the core welcomed it.

## Hiro League 0.3.24 · build 26 - Thu, Dec 10, 2026, 7:15 PM

### Core

#### Added

- The admin has a Background work page, under Configuration: every job the core keeps for later (reminders, memory saves, messages waiting to go out, app upgrades, knowledge imports, model downloads), with its stage, its steps and its runs. The owner can run a failed job again or clear it.
- Preferences › Agent › Chat has "How long a message keeps trying" (10 hours by default): a message that can't go out is tried again, a minute later at first and up to an hour apart, until that time is over.
- `hiro service install` on Linux and the Mac moves a core that ran as a person to its own account, once: it copies the data, checks the copy, keeps the old folder beside it, and goes back by itself if the core doesn't start.

#### Changed

- On Linux and the Mac the core runs under its own account, `hiro`. Its program belongs to root and its data is in its own home, so the core can't change what an administrator step runs. The person who installs it joins the `hiro` group and signs in again to use the `hiro` command.
- Work that a restart interrupts goes on at the next start from the step it reached: a memory save, an app's upgrade, a knowledge import, a local model's download, a missed-messages notice. The owner is told once when a job gives up.
- A message is kept with each way it goes out (the channel the person wrote on, the device app, WhatsApp), and each is sent again on its own. A WhatsApp sign-in or a device connecting sends what waits for it at once.
- A house notice held for quiet hours survives a restart, and a newer notice about the same part replaces the older one still waiting.
- A conversation's memory is saved once it has been quiet for its idle hours, instead of by an hourly sweep. A piece that fails three times is skipped, so the later ones are still remembered.
- The Events page's Wake-ups tab moves to Background work.
- `hiro uninstall`, `hiro teardown --purge` and `hiro workspaces remove --purge` remove the installed apps first. Their data is kept unless `--purge`.
- `hiro channel enable` and `disable` start or stop the channel at once. A channel that fails to start stays off, and says why.
- `hiro device revoke` and `hiro provider remove` exit 1 for a device or provider that doesn't exist.
- Knowledge commands run through the running core, and an import is a job the command follows.
- Pair again is refused while the app is connected, from the command line too.
- Codex installs without running its package's install scripts.
- The Windows service keeps its newest 3 releases.

#### Removed

- **Breaking:** `hiro service install --user` is gone on Linux and the Mac: the core always runs as its own account. Drop the option from any script that passes it.

#### Fixed

- A person's message is no longer lost when the database is busy: it is kept once the database answers, and a channel that couldn't hand it over sends it again.
- A message whose save failed is answered once, instead of twice with two paid AI turns.
- An app's message to someone with no WhatsApp number is no longer kept as said when nothing went out.
- A stop before a missed-messages notice went out no longer loses the notice, and a second try never says it twice.
- A channel that keeps crashing no longer holds the whole core for seconds on Windows while another program reads the state file.
- On Windows the `hiro` command finds the installed service's core when the person has no workspace of their own, and a second workspace beside the service is refused.
- Read commands such as `hiro status` work from another account, and say in words when a database is read-only.
- `hiro status`, the admin's dashboard and its Workspaces page no longer create a workspace's folder by reading it.
- A setting saved while the core is starting reaches it.
- A wrong profile name or a bad preference is one sentence instead of a long validation dump.
- A command run with the core stopped no longer warns "Domain event dropped".
- Piped `hiro` output on Windows no longer fails on arrows and other non-ASCII characters.
- On Windows an app's upgrade that goes back no longer leaves the new version running after a crash.
- `hiro service install` on Linux restarts a core that is already running, so it runs the new release.

## Hiro League 0.3.23 · build 25 - Thu, Dec 10, 2026, 6:57 PM [FAILED]

### Core

#### Added

- The admin has a Background work page, under Configuration: every job the core keeps for later (reminders, memory saves, messages waiting to go out, app upgrades, knowledge imports, model downloads), with its stage, its steps and its runs. The owner can run a failed job again or clear it.
- Preferences › Agent › Chat has "How long a message keeps trying" (10 hours by default): a message that can't go out is tried again, a minute later at first and up to an hour apart, until that time is over.
- `hiro service install` on Linux and the Mac moves a core that ran as a person to its own account, once: it copies the data, checks the copy, keeps the old folder beside it, and goes back by itself if the core doesn't start.

#### Changed

- On Linux and the Mac the core runs under its own account, `hiro`. Its program belongs to root and its data is in its own home, so the core can't change what an administrator step runs. The person who installs it joins the `hiro` group and signs in again to use the `hiro` command.
- Work that a restart interrupts goes on at the next start from the step it reached: a memory save, an app's upgrade, a knowledge import, a local model's download, a missed-messages notice. The owner is told once when a job gives up.
- A message is kept with each way it goes out (the channel the person wrote on, the device app, WhatsApp), and each is sent again on its own. A WhatsApp sign-in or a device connecting sends what waits for it at once.
- A house notice held for quiet hours survives a restart, and a newer notice about the same part replaces the older one still waiting.
- A conversation's memory is saved once it has been quiet for its idle hours, instead of by an hourly sweep. A piece that fails three times is skipped, so the later ones are still remembered.
- The Events page's Wake-ups tab moves to Background work.
- `hiro uninstall`, `hiro teardown --purge` and `hiro workspaces remove --purge` remove the installed apps first. Their data is kept unless `--purge`.
- `hiro channel enable` and `disable` start or stop the channel at once. A channel that fails to start stays off, and says why.
- `hiro device revoke` and `hiro provider remove` exit 1 for a device or provider that doesn't exist.
- Knowledge commands run through the running core, and an import is a job the command follows.
- Pair again is refused while the app is connected, from the command line too.
- Codex installs without running its package's install scripts.
- The Windows service keeps its newest 3 releases.

#### Removed

- **Breaking:** `hiro service install --user` is gone on Linux and the Mac: the core always runs as its own account. Drop the option from any script that passes it.

#### Fixed

- A person's message is no longer lost when the database is busy: it is kept once the database answers, and a channel that couldn't hand it over sends it again.
- A message whose save failed is answered once, instead of twice with two paid AI turns.
- An app's message to someone with no WhatsApp number is no longer kept as said when nothing went out.
- A stop before a missed-messages notice went out no longer loses the notice, and a second try never says it twice.
- A channel that keeps crashing no longer holds the whole core for seconds on Windows while another program reads the state file.
- On Windows the `hiro` command finds the installed service's core when the person has no workspace of their own, and a second workspace beside the service is refused.
- Read commands such as `hiro status` work from another account, and say in words when a database is read-only.
- `hiro status`, the admin's dashboard and its Workspaces page no longer create a workspace's folder by reading it.
- A setting saved while the core is starting reaches it.
- A wrong profile name or a bad preference is one sentence instead of a long validation dump.
- A command run with the core stopped no longer warns "Domain event dropped".
- Piped `hiro` output on Windows no longer fails on arrows and other non-ASCII characters.
- On Windows an app's upgrade that goes back no longer leaves the new version running after a crash.
- `hiro service install` on Linux restarts a core that is already running, so it runs the new release.

## Hiro League 0.3.22 · build 24 - Tue, Dec 8, 2026, 1:36 PM

### Core

#### Added

- Every AI, voice, embedding, reranker and image profile has a daily limit, which can't be removed. A new profile starts at $1 a day; at the upgrade each existing profile gets $1, or twice its busiest day of the last month when that is more.
- Speech to text has its own daily limit in Preferences, beside its model.
- A plan tool's panel (Claude Code, Codex) sets the plan's price and worth, shows what this month's asks were worth, and shows its daily limit in both plan dollars and API prices.
- Preferences › General › Logs has "Keep conversation text in logs and diagnostics", and a size limit for the logs folder (2 GB by default).

#### Changed

- The family's words are kept out of the logs, the stories and Graph Runs unless the owner turns that setting on. A new house starts with it off; an existing house keeps the words, as before.
- Every reply's AI rounds count against their profile's daily limit, a person's own turn included. Past the limit the reply moves to a backup profile under its limit; when every one is at its limit, the person is told which limit stopped it.
- A voice note past speech to text's daily limit is answered with that limit, instead of "couldn't understand the audio".
- The reminder agent says its daily limit is used, instead of "couldn't be reached".
- The admin asks you to confirm a daily limit over $20.
- Codex asks count against their profile at the plan's price, like Claude Code's.
- Claude Code and Codex update once a week, and only when a newer version is out. The Update button does the same.
- The logs folder keeps to its size limit: files older than 30 days go first, then the oldest files; today's logs are always kept.
- The setup item "Spoken replies" is done only when Hiro's voice is picked and Google's key is set.

#### Fixed

- No AI cost is lost when its save fails: it is kept aside and added at the next save, and the daily limits count it meanwhile.
- A memory step that falls back to another profile on the same model is no longer refused for the first profile's limit.
- Knowledge indexed with a Gemini embedding model fits the knowledge store again.
- On a Mac the core no longer runs out of open files under load.
- A reply waiting to be sent after a restart goes out even when the database is busy, instead of failing with "database is locked".
- The first messages to a new house no longer lose a missed-messages notice when they arrive together.

### Device app

#### Added

- An app too old for the core says "Update the app", instead of "Pair again". The web version reloads itself.
- Arabic messages, transcripts and spoken replies read right to left and start at the right side of their bubble. A phone set to Arabic lays the whole app out right to left.
- Screen readers read each delivery tick: sending, sent, delivered, read or not sent.

#### Changed

- Release builds are signed with the release key, so a new build installs over the last one.

### Backend kit

#### Added

- `hiro_commons.sqlite.opened` opens a SQLite connection for one block, commits or rolls back as `with sqlite3.connect()` does, then closes it.
- `hiro_commons.open_files.raise_open_files_limit` raises a process's open-files limit up to what the system allows.

#### Changed

- A log field named for a person's words is written as its size unless the process keeps the words (`hiro_commons.logging_foundation.words`).

### Channel SDK

#### Added

- The device app and the core exchange their versions at sign-in. A core one step ahead still talks to the app, and the core refuses an app older than `OLDEST_DEVICE_APP` with `auth_failed` code `update_app`.

## Hiro League 0.3.21 · build 23 - Tue, Dec 8, 2026, 12:53 PM [FAILED]

### Core

#### Added

- Every AI, voice, embedding, reranker and image profile has a daily limit, which can't be removed. A new profile starts at $1 a day; at the upgrade each existing profile gets $1, or twice its busiest day of the last month when that is more.
- Speech to text has its own daily limit in Preferences, beside its model.
- A plan tool's panel (Claude Code, Codex) sets the plan's price and worth, shows what this month's asks were worth, and shows its daily limit in both plan dollars and API prices.
- Preferences › General › Logs has "Keep conversation text in logs and diagnostics", and a size limit for the logs folder (2 GB by default).

#### Changed

- The family's words are kept out of the logs, the stories and Graph Runs unless the owner turns that setting on. A new house starts with it off; an existing house keeps the words, as before.
- Every reply's AI rounds count against their profile's daily limit, a person's own turn included. Past the limit the reply moves to a backup profile under its limit; when every one is at its limit, the person is told which limit stopped it.
- A voice note past speech to text's daily limit is answered with that limit, instead of "couldn't understand the audio".
- The reminder agent says its daily limit is used, instead of "couldn't be reached".
- The admin asks you to confirm a daily limit over $20.
- Codex asks count against their profile at the plan's price, like Claude Code's.
- Claude Code and Codex update once a week, and only when a newer version is out. The Update button does the same.
- The logs folder keeps to its size limit: files older than 30 days go first, then the oldest files; today's logs are always kept.
- The setup item "Spoken replies" is done only when Hiro's voice is picked and Google's key is set.

#### Fixed

- No AI cost is lost when its save fails: it is kept aside and added at the next save, and the daily limits count it meanwhile.
- A memory step that falls back to another profile on the same model is no longer refused for the first profile's limit.
- Knowledge indexed with a Gemini embedding model fits the knowledge store again.
- On a Mac the core no longer runs out of open files under load.
- A reply waiting to be sent after a restart goes out even when the database is busy, instead of failing with "database is locked".
- The first messages to a new house no longer lose a missed-messages notice when they arrive together.

### Device app

#### Added

- An app too old for the core says "Update the app", instead of "Pair again". The web version reloads itself.
- Arabic messages, transcripts and spoken replies read right to left and start at the right side of their bubble. A phone set to Arabic lays the whole app out right to left.
- Screen readers read each delivery tick: sending, sent, delivered, read or not sent.

#### Changed

- Release builds are signed with the release key, so a new build installs over the last one.

### Backend kit

#### Added

- `hiro_commons.sqlite.opened` opens a SQLite connection for one block, commits or rolls back as `with sqlite3.connect()` does, then closes it.
- `hiro_commons.open_files.raise_open_files_limit` raises a process's open-files limit up to what the system allows.

#### Changed

- A log field named for a person's words is written as its size unless the process keeps the words (`hiro_commons.logging_foundation.words`).

### Channel SDK

#### Added

- The device app and the core exchange their versions at sign-in. A core one step ahead still talks to the app, and the core refuses an app older than `OLDEST_DEVICE_APP` with `auth_failed` code `update_app`.

## Hiro League 0.3.20 · build 22 - Mon, Dec 7, 2026, 6:07 PM

### Core

#### Added

- Hiro knows what it told people through an app, a reminder or a check-in: a message sent for an app such as HomeHiro shows in Hiro's next answers to that person.

#### Changed

- A message an app sends is kept in each recipient's own chat, not only the owner's.
- Hiro reads the conversation from the chat itself. Its own messages say who they were sent for, past tool uses show as one short line each, and a picture someone sent is remembered by its description in later turns.
- The core's workspace database no longer grows with every turn. Hiro's old copies of past turns are removed at the first start after the upgrade.

## Hiro League 0.3.19 · build 21 - Mon, Dec 7, 2026, 1:02 PM

### Core

#### Fixed

- A WhatsApp message the core can't read is kept and goes through once WhatsApp is fixed, instead of being lost.
- Hiro no longer tells people that its earlier answer "wasn't a live read" after a plain greeting.
- A house notice's log line says its WhatsApp copy isn't sent while WhatsApp is away, instead of saying it waits.
- A reply's "Sent" log line names the person it answers instead of "unknown".

## Hiro League 0.3.18 · build 20 - Mon, Dec 7, 2026, 7:51 AM

### Core

#### Fixed

- WhatsApp messages to Hiro reach it again: since 0.3.12 each one was lost before Hiro saw it.

## Hiro League 0.3.17 · build 19 - Mon, Dec 7, 2026, 6:28 AM

### Core

#### Added

- When WhatsApp, the gateway or another part goes down, the owner is told once in chat and on WhatsApp, and told again when it is back. During quiet hours the WhatsApp copy waits until they end.
- **Channels** shows a Down status and a **Start again** button for a part that is down. This includes the devices channel.
- Phones can remove their own pairing. **Devices** shows when each phone was last seen and how many connections it has, and warns when one device is connected from two places.

#### Changed

- A part that has used up its restarts keeps trying, at the longest wait, until it is back. The setting now reads "Restarts before it counts as down".
- A phone's pass is renewed while the phone keeps talking to the core. Phones paired more than 30 days ago get a fresh pass at their first start.
- Voice notes can be up to 3 minutes long.
- WhatsApp's blue ticks appear when Hiro's reply is sent, not when Hiro starts answering.

#### Fixed

- A reply sent while WhatsApp or the gateway restarts is no longer lost: it waits, then goes once, oldest first, when the channel is back.
- A message WhatsApp received while the core was down or busy is no longer lost: WhatsApp keeps it until the core has saved it, then sends it again.
- A message that fails before Hiro can answer gets a short reply, not silence.
- One slow voice note or a stuck WhatsApp no longer holds up other people's messages and replies.
- A missed-message notice no longer gets lost while WhatsApp is still starting.
- A message whose attachment fails is kept without the attachment, so it is no longer reported as missed at the next start.
- On Linux and macOS, a second WhatsApp client no longer runs beside the first after its launcher dies. A channel no longer keeps running after the core that started it has ended.
- A message's details are no longer lost when many saves happen at the same moment.
- A phone that is refused stops retrying, and a phone the core no longer knows shows **Pair again**.
- A long spoken reply no longer cuts the core's link to the gateway.
- Phone requests and history pages no longer slow the core down.
- Many phones connecting at once no longer get a message refused with a database error on Linux.
- An older workspace opened by the server and a command at the same moment no longer fails to start.
- Hiro's answer keeps to its time budget, falling back to the AI profile's backup models when a model is slow or fails.
- A chat whose last tool call was left unfinished starts its next turn cleanly.
- Changing memory settings, or stopping the core, no longer loses memory that is still being saved.
- A memory window that keeps failing is skipped after a few tries and shown in **Graph Runs**, so it no longer blocks the rest.
- **Graph Runs** keeps showing new runs after its log file rolls over.
- The PC service install accepts a checkout's top folder, refuses admin pages older than their source (and gives the command to build them), and asks for AI keys only when Hiro has no owner yet.

#### Security

- When Hiro reports an app's status, it reads only the line the owner approved, and only for apps the person asking may use.
- Pairing tries are checked and counted in a single step, so they can't be raced, and the gateway limits how many pairings can be open at once.

### Device app

#### Added

- **Pair again:** when the core no longer knows this device, a banner on the chat and channel screens offers to pair again.
- **Disconnect** removes the device from the core and asks whether to keep or remove the chats stored on it.

#### Fixed

- A message sent while the line was down goes again after a reconnect, even across a restart of the app. One that is too old, or whose recording is gone, is marked failed.
- Coming back to the app reconnects it right away.
- A long spoken reply plays.
- Upgrading the app no longer loses its stored chats.

### Channel SDK

#### Added

- `ChannelPlugin.deliver` answers the core's `channel.deliver` hand-over of a reply. Raise `ChannelNotSent` when the reply can't go now (the core sends it again at the next sign-in), or `ChannelRefused` when it is refused for good. A plugin that doesn't override it answers once `send` returns.
- The tick's data carries `kept`, which says whether the core saved the message.
- A plugin's runner ends when the core that started it ends (`HIRO_CORE_PID`).

## Hiro League 0.3.16 · build 18 - Mon, Dec 7, 2026, 5:36 AM [FAILED]

### Core

#### Added

- When WhatsApp, the gateway or another part goes down, the owner is told once in chat and on WhatsApp, and told again when it is back. During quiet hours the WhatsApp copy waits until they end.
- **Channels** shows a Down status and a **Start again** button for a part that is down. This includes the devices channel.
- Phones can remove their own pairing. **Devices** shows when each phone was last seen and how many connections it has, and warns when one device is connected from two places.

#### Changed

- A part that has used up its restarts keeps trying, at the longest wait, until it is back. The setting now reads "Restarts before it counts as down".
- A phone's pass is renewed while the phone keeps talking to the core. Phones paired more than 30 days ago get a fresh pass at their first start.
- Voice notes can be up to 3 minutes long.
- WhatsApp's blue ticks appear when Hiro's reply is sent, not when Hiro starts answering.

#### Fixed

- A reply sent while WhatsApp or the gateway restarts is no longer lost: it waits, then goes once, oldest first, when the channel is back.
- A message WhatsApp received while the core was down or busy is no longer lost: WhatsApp keeps it until the core has saved it, then sends it again.
- A message that fails before Hiro can answer gets a short reply, not silence.
- One slow voice note or a stuck WhatsApp no longer holds up other people's messages and replies.
- A missed-message notice no longer gets lost while WhatsApp is still starting.
- A message whose attachment fails is kept without the attachment, so it is no longer reported as missed at the next start.
- On Linux and macOS, a second WhatsApp client no longer runs beside the first after its launcher dies. A channel no longer keeps running after the core that started it has ended.
- A message's details are no longer lost when many saves happen at the same moment.
- A phone that is refused stops retrying, and a phone the core no longer knows shows **Pair again**.
- A long spoken reply no longer cuts the core's link to the gateway.
- Phone requests and history pages no longer slow the core down.
- Hiro's answer keeps to its time budget, falling back to the AI profile's backup models when a model is slow or fails.
- A chat whose last tool call was left unfinished starts its next turn cleanly.
- Changing memory settings, or stopping the core, no longer loses memory that is still being saved.
- A memory window that keeps failing is skipped after a few tries and shown in **Graph Runs**, so it no longer blocks the rest.
- **Graph Runs** keeps showing new runs after its log file rolls over.
- The PC service install accepts a checkout's top folder, refuses admin pages older than their source (and gives the command to build them), and asks for AI keys only when Hiro has no owner yet.

#### Security

- When Hiro reports an app's status, it reads only the line the owner approved, and only for apps the person asking may use.
- Pairing tries are checked and counted in a single step, so they can't be raced, and the gateway limits how many pairings can be open at once.

### Device app

#### Added

- **Pair again:** when the core no longer knows this device, a banner on the chat and channel screens offers to pair again.
- **Disconnect** removes the device from the core and asks whether to keep or remove the chats stored on it.

#### Fixed

- A message sent while the line was down goes again after a reconnect, even across a restart of the app. One that is too old, or whose recording is gone, is marked failed.
- Coming back to the app reconnects it right away.
- A long spoken reply plays.
- Upgrading the app no longer loses its stored chats.

### Channel SDK

#### Added

- `ChannelPlugin.deliver` answers the core's `channel.deliver` hand-over of a reply. Raise `ChannelNotSent` when the reply can't go now (the core sends it again at the next sign-in), or `ChannelRefused` when it is refused for good. A plugin that doesn't override it answers once `send` returns.
- The tick's data carries `kept`, which says whether the core saved the message.
- A plugin's runner ends when the core that started it ends (`HIRO_CORE_PID`).

## Hiro League 0.3.15 · build 17 - Mon, Dec 7, 2026, 1:10 AM

### Core

#### Added

- Hiro keeps reminders: ask it in chat to remind you of something, change a reminder, or say it is done, and it keeps them for you; a day with no time gets a suitable time, said in its reply.
- A due reminder reaches you at its time, in the character's voice, in the core's chat and the device app, with its early alerts; several due at once come as one message.
- Repeating reminders: every few hours, days, weeks on chosen days, months on a day or a weekday, or years, with skipped dates, a start, an end date or a count. Done closes this time only.
- **Your reminders** (Operations) lists your reminders: edit them, tick one done, and see each one's details, schedule, follow-up, history and aspects in its side panel.
- Hiro reads your reminders again in the morning, at midday and in the evening, keeps their words up to date, and may plan a check-in about one.
- Hiro can keep a quiet reminder of its own idea; it is never said at a time, and comes up only as a check-in.
- **Settings › Reminders and limits** sets how often Hiro may start a conversation with each person, the parts of the day, and how its messages are worded. A check-in a limit holds waits and is sent later; a reminder you asked for always comes at its time.
- **Reminders on WhatsApp** on each person's card on the People page sends their reminders to WhatsApp too; it is on by default.
- The chat marks a message Hiro started with **Started by Hiro**.
- **Events** (Configuration) shows each event Hiro handled and its way through the limits, what waits, the wake-ups, the reminder looks, and in a chat turn each tool Hiro called with its answer; each is kept 30 days.
- **Settings › General › Features** lets the owner switch Reminders off for everyone: its page, Hiro's reminder tools and its messages stop, and Hiro says it is switched off when asked to keep one.
- **Settings › Agent › Reminders** sets the reminder agent's AI profile and its three editable prompts.

#### Changed

- Hiro answers what is planned from your reminders, not from memory alone.
- Hiro knows the house's time on every turn, so "in 3 minutes" is three minutes from now.

#### Fixed

- Upgrading an app on Windows keeps both copies of its data, the first and the one taken at the stop; they could get one name and become one copy.

### Backend kit

#### Added

- `hiro_commons.timestamps.dated_datetime` writes a moment that stays true when read on another day ("Mon, Sep 28, 9:05 AM", never "Today").

## Hiro League 0.3.14 · build 16 - Mon, Dec 7, 2026, 12:49 AM

### Core

#### Added

- Everyone whose role opens no settings can pair their own phone from their home page with **Pair my phone**.

#### Changed

- A phone is paired only for the person signed in; only an owner pairs a phone for someone else, moves anyone's phone, or removes an owner's phone. The Devices page offers others only themselves and locks the owners' phones.
- **Pair again** and the apps' address on the Extensions page are the owner's alone, and **Pair again** waits until the app is disconnected.
- Creating and removing a workspace is the owner's alone.
- Removing a workspace with its files deletes the folder only when it is that workspace's own; any other folder is kept, and the removal says so.
- Removing workspaces or uninstalling with their files runs only in the `hiro` command on the machine, never through the core's control port.
- An app can't claim a name that belongs to another device in the house, such as `homeassistant.local`, or this machine's own name.

#### Fixed

- A damaged character file no longer stops Hiro from starting over and over.
- Changing a character's photo no longer loses the old photo when the save fails.
- Another account on the machine that runs `hiro` is told it can't read Hiro's workspace, instead of a crash.

#### Security

- The family's files (the workspaces, the master key, the WhatsApp session) are readable only by the account that runs Hiro, on Linux and the Mac.
- The master key and the characters are saved safely, so a crash mid-save never leaves a torn file.
- The installer's administrator step refuses links inside Hiro's folders.
- Channel plugins such as WhatsApp start without the AI providers' keys.
- Voice and photo messages from phones are read only from what they carry; an address inside one is never visited.
- The admin's and the control port's lists of their routes are no longer served.
- Wrong passwords at the admin's sign-in are counted per address as well as per name.
- Signing in to an app from the admin works only for an app the person's roles open.
- Only an owner can act on a workspace other than the one the admin runs.

## Hiro League 0.3.13 · build 15 - Sun, Dec 6, 2026, 4:06 PM

### Core

#### Added

- Apps can read whether each plan tool (Claude Code, Codex) is signed in, when its sign-in ends, and whether its asks fail to sign in, so System health can warn before and when an AI profile on a plan stops working.
- **Logs › AI usage** shows the output tokens of each call ("Tokens out each").

#### Changed

- Hiro's chat profile answers with up to 8,192 output tokens by default, so a model's own thinking no longer cuts a reply short.

#### Fixed

- A plan tool whose login has run out is now seen as failing from its first failed ask, even while it still says it is signed in.

### Backend kit

#### Added

- `core_ai.plans()` reads each plan tool's sign-in from the core (`CorePlanTool`: `signed_in`, `ends_at`, `attention`, `failing_since`).

### Channel SDK

#### Added

- `METHOD_AI_PLANS` (`ai.plans`), open to every paired app.

## Hiro League 0.3.12 · build 14 - Sat, Dec 5, 2026, 3:08 PM

### Core

#### Added

- Hiro answers a message only while it is young (Settings › Agent, advanced, 10 minutes by default): messages that waited longer, such as those WhatsApp holds while the server is off, are not answered, and their conversation gets one notice of what was missed.
- A turn of Hiro has a cap on its tool rounds and a time limit (Settings › Agent › Chat Settings, advanced): a turn that runs past them ends with a short answer instead of running on.
- Settings › Agent › Tools: a switch for each tool Hiro can use, and a main switch for all of them.
- Voice, embedding, rerank and image AI profiles take a daily dollar limit, and every AI call, Hiro's own jobs included, counts toward its profile's limit on the AI usage page.
- The status (the Extensions page, `hiro status`) shows the health of each channel part and the gateway; a part that keeps crashing shows as stopped, with why.
- Settings › General › Channels: how long a send to a channel may take and how often a stopped channel part is started again.

#### Changed

- Gemini is the one voice provider: OpenAI retires its voice models on January 6, 2027, so a voice profile on an OpenAI model moves to Gemini's recommended speech model with the voice Kore, keeping its name and style. The Speed setting is gone.
- A change made with the `hiro` command while the server runs is made by the server itself, at once: a revoked phone is cut off, a removed person leaves the channels, and a new provider key is used without a restart.
- A conversation runs one turn at a time, in the order its messages arrived, and the next message no longer waits for the previous turn's memory step.
- On Linux, each app the server installs runs in a group of its own and can't change the server's files. An app installed before keeps working; `hiro extension list` and the Extensions page flag it, and `hiro extension repair <app>` (run with sudo) moves it to its own group.
- **Breaking:** On Windows, the front door's admin is reached through a private socket: run `hiro service install` again, as administrator, on each Windows machine that runs the service.

#### Fixed

- A chat message is saved before its tick goes out, so a message is never lost when the server stops or restarts; messages the last stop left unanswered are reported once at the next start.
- While the server starts, a new message waits for Hiro instead of being dropped.
- A message sent again by a phone is answered once.
- One failed send to WhatsApp or the devices channel no longer stops every later reply until a restart, and a crashed channel part is started again by itself.
- A setting changed with the `hiro` command is no longer undone by the server's next save, and the databases no longer answer "database is locked" under load.
- Two browser tabs of the web app both work: the second tab is no longer refused and retried forever.
- A settings file, the workspace list or the stored keys' index that can't be read is shown as an error naming the file and its kept copy, never silently emptied; each save keeps the previous file as a copy.
- A `hiro` command run by another account on Linux or macOS now says it can't read the server's token, instead of crashing beside the running server.
- A saved provider key no longer interrupts a memory save in progress.
- The summary of a settings conversion appears in the server's log.

#### Security

- The server's control port refuses any request without the workspace's token, written anew at each start and readable only by the server's account; tools meant for the command line only, such as the owner's password and the setup link, can't be run through it.
- A device's pairing code stops working after five wrong tries, as an app's already does.
- An app can no longer claim the server's own ports as its site name.

### Channel SDK

#### Fixed

- An app keeps its key when the core refuses it for a reason the SDK doesn't know, shows the core's words and tries again; only "not paired" and a bad signature erase the key.

## Hiro League 0.3.11 · build 13 - Sat, Dec 5, 2026, 2:33 AM

### Core

#### Changed

- The Settings → Agent field "Max retained messages" is now "Conversation messages kept": it counts only your messages and Hiro's replies, and keeps whole exchanges, the newest one always.

#### Fixed

- Hiro no longer forgets the earlier conversation after an answer that used several tools.

## Hiro League 0.3.10 · build 12 - Sat, Dec 5, 2026, 1:45 AM

No user-facing changes.

## Hiro League 0.3.9 · build 11 - Thu, Dec 3, 2026, 9:17 PM

### Core

#### Added

- Paired apps can read how many AI questions every app asked, and what they cost, by hour for up to the last 93 days; no question's text or person is included.

### Backend kit

#### Added

- `core_ai.usage` reads the core's AI questions and costs per app and hour, for an app that shows them.

### Channel SDK

#### Added

- Every paired app may call `ai.usage` without asking for it at pairing.

## Hiro League 0.3.8 · build 10 - Thu, Dec 3, 2026, 8:52 PM [FAILED]

### Core

#### Added

- Paired apps can read how many AI questions every app asked, and what they cost, by hour for up to the last 93 days; no question's text or person is included.

### Backend kit

#### Added

- `core_ai.usage` reads the core's AI questions and costs per app and hour, for an app that shows them.

### Channel SDK

#### Added

- Every paired app may call `ai.usage` without asking for it at pairing.

## Hiro League 0.3.7 · build 9 - Thu, Dec 3, 2026, 2:57 PM

### Core

#### Fixed

- AI asks answered through Claude Code or Codex no longer fail with "isn't installed yet" while the nightly update of those tools runs: the update installs beside them and takes their place at a moment no ask runs.

## Hiro League 0.3.6 · build 8 - Thu, Dec 3, 2026, 3:20 AM

No user-facing changes.

## Hiro League 0.3.5 · build 7 - Tue, Dec 1, 2026, 1:22 PM

### Core

#### Added

- An update now tries its database changes on a copy of the databases first; when a change fails or would lose rows, the running version starts again with nothing changed. Before updating, install the new `hiro-db-snapshot` helper and add its `trial` command to the deploy's sudoers line (the server deploy guide, Sudoers line).

## Hiro League 0.3.4 · build 6 - Tue, Dec 1, 2026, 2:11 AM

No user-facing changes.

## Hiro League 0.3.3 · build 5 - Tue, Dec 1, 2026, 1:07 AM

### Core

#### Fixed

- The core installs on an Intel Mac: there it keeps the last versions of torch, onnxruntime, cryptography and NumPy built for an Intel Mac.
- A channel installed under a folder whose name has spaces, as Hiro's home is on a Mac, is set up by its full path and starts, with no warning.
- LM Studio and Ollama no longer add warnings to the logs' problems each time the Providers page opens when nobody set them up and they aren't running.

## Hiro League 0.3.2 · build 4 - Tue, Dec 1, 2026, 12:29 AM

### Core

#### Added

- A new install prints and opens a one-time setup link to a welcome wizard: the owner's name and password, an AI key, a first hello, then the optional items.
- `hiro service install` shows each of its six steps done or failed with what to do, and a second run goes on from the step that failed. The admin's Server › Setup tab lists the same steps, with Check again.
- The install can look for AI provider keys in its terminal, with your yes, and the wizard lists them as Found at install.
- `hiro setup` lists and fills the core's setup items and each connected app's, through the running server.
- The dashboard's Getting started card shows the real setup list, done items first.
- The Extensions page opens an app's setup sheet: its approval, its settings and who can use it.
- An app's upgrade shows what's new in each release since the installed one, then the new version's asks and needed items, before it runs. A core upgrade shows its What's new once.

#### Changed

- The AI setup item shows the models a key picks for chat, listening and memory, and each can be changed; left empty, the recommended one is taken.
- An AI key no longer picks Hiro's voice: spoken replies wait until they are set up.
- Settings' model picker marks each job Required, Recommended or Optional.
- New model picks take effect without a restart.
- A new workspace gives phones the gateway's LAN name (`ws://gate.<name>.local`) instead of localhost.
- When the server stops answering for more than 2 seconds, its log's warning names where it was held.

#### Fixed

- Hiro answers when the chat model has no memory model: the server starts with memory off and says why.
- A fresh install on Linux starts its service: the service's account owns its logs folder.
- On Linux, an install after an uninstall no longer stops at its first step.
- The install's front door step no longer fails when another program's pages pass through Caddy.
- The core no longer stops answering for several seconds at its first start on a fresh Windows: it publishes its LAN names and starts its channels without holding everything else.

### Backend kit

#### Added

- `extension.setup_save`: the kit checks a setup item's values (the SDK's rules, then the step's own `check`) and saves only when both pass. `SetupStep` takes `level`, `group`, `fields`, `values`, `check`, `save` and `next`; `SetupInput` takes `placeholder`, `hint` and `use`.

### Build kit

#### Added

- An app's package carries its `CHANGELOG.md`, which the core shows before an upgrade.

### Channel SDK

#### Added

- `SetupItem` is the one setup shape for the core and every app: `level`, `group`, `fields`, `link` and `next`. An option can depend on another field (`depends_on`, `when`) and be marked `recommended`; `offers.check_values` holds the rules every value follows; `SetupSaved.said` says what was set.

## Hiro League 0.3.1 · build 3 - Tue, Dec 1, 2026, 12:16 AM [FAILED]

### Core

#### Changed

- When the server stops answering for more than 2 seconds, its log's warning names where it was held.

#### Fixed

- The core no longer stops answering for several seconds at its first start on a fresh Windows: it publishes its LAN names and starts its channels without holding everything else.

## Hiro League 0.3.0 · build 2 - Mon, Nov 30, 2026, 7:30 PM

### Core

#### Added

- The admin's menu footer shows the core's version and build, and opens About.
- The Extensions page shows each extension's version and build, the Hiro League release it is built with, and marks it Behind or Needs a newer core.

#### Changed

- The server runs the core from its own packages, each carrying the release's version, so what runs always names its release.

#### Fixed

- The channels say their real version instead of 0.1.0.

### Backend kit

#### Added

- `hiro_extension_kit.version.answer()`: the version answer an app's `GET /api/health` adds: its version and build, the release it is built with, the core it runs on, whether it is behind, and the core it needs.
- `hiro_commons.versions` reads a piece's version, build and the release it is built with, and says whether an app is behind or needs a newer core.

#### Changed

- `hiro-extension-kit` and `hiro-commons` are on Hiro League's 0.3 line; an app takes them with `uv lock`.

### UI kit

#### Added

- The menu footer shows the app's version line and opens an About sheet with the release it is built with, the core it runs on, and a warning when it needs a newer core. `AppShell` takes the core admin's own version in `version`.

### Build kit

#### Added

- Each app's image is built with its version and the Hiro League release its kits come from, handed as `HIRO_VERSION` and `HIRO_BUILT_WITH`.

### Channel SDK

#### Added

- An extension's declaration carries its `build` and `built_with`, and a package's manifest its `build`, `built_with` and the core it needs (that release or newer).
