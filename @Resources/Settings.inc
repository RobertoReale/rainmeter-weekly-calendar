; ======================================================================
;  WeeklyCalendar - CONFIGURATION SETTINGS
;  Most of these can also be changed from the calendar: right-click >
;  Settings... (they are saved in Private.inc, which wins over this file).
;  After saving changes here: right-click the skin and select "Refresh skin"
;  (or right-click the Rainmeter tray icon and choose "Refresh all").
; ======================================================================

[Variables]

; ---------------------------------------------------------------------
;  1) iCAL CALENDAR ADDRESSES (REQUIRED)
; ---------------------------------------------------------------------
;  The addresses are stored in @Resources\Private.inc (ignored by git, created
;  automatically on first load). Right-click the skin > "Calendar addresses".
;  Google Calendar -> Settings (gear icon) -> (your calendar name)
;  -> "Integrate calendar" -> "Secret address in iCal format".
;  KEEP IT PRIVATE: anyone with this link can view your events.
;  You can add up to 6 calendars (each rendered with its own color), for example:
;   - public holidays: Google Calendar -> Settings -> "Holidays in <country>" ->
;     "Public address in iCal format" (Italy:
;     https://calendar.google.com/calendar/ical/it.italian%23holiday%40group.v.calendar.google.com/public/basic.ics)
;   - Google Tasks: they are not part of any iCal address; publish them with
;     tools\GoogleTasksFeed.gs (see README, "Showing Google Tasks").
;   - birthdays of your contacts: the same script's address with ?feed=birthdays at the end
;     (README, "Birthdays").
;  The empty values below are only fallbacks: do not paste your addresses here.
IcalUrl1=
IcalUrl2=
IcalUrl3=
IcalUrl4=
IcalUrl5=
IcalUrl6=

; Sync interval in minutes (how often to redownload the calendar feed)
RefreshMinutes=10

; ---------------------------------------------------------------------
;  2) LANGUAGE AND FIRST DAY OF WEEK
; ---------------------------------------------------------------------
;  Language: en (English) or it (Italian)
Language=en

;  FirstDay: 1 = Monday, 0 = Sunday, 6 = Saturday
FirstDay=1

; ---------------------------------------------------------------------
;  3) DIMENSIONS AND VISIBLE HOURS
; ---------------------------------------------------------------------
;  Skin dimensions in pixels.
;  Tip: if your Windows display scaling is 125% or 150%, reduce Width and Height
;  (for example, 1500 x 900 on 1080p).
;  You can also resize the skin with the mouse (drag the grip in its bottom right corner)
;  or from the right-click menu (Size: small / medium / large). That size is saved in
;  Private.inc and wins over these values; right-click > "Original size (from the
;  settings)" goes back to them.
Width=1400
Height=800

;  Base visible time range (whole hours, 0-24).
;  The number of visible hours displayed on screen is: EndHour - StartHour (e.g. 20 - 8 = 12 hours).
StartHour=8
EndHour=20

;  AutoScroll=1: automatically shifts the visible hours down in the afternoon/evening
;  so you can always see upcoming evening events (e.g. past 19:00 / 7 PM).
;  Set to 0 to keep the view fixed at StartHour unless scrolled manually.
AutoScroll=1

;  AutoScrollHour: the hour of the day (0-23) after which the view automatically shifts down (default: 14 = 2:00 PM).
AutoScrollHour=14

;  View: day, 3day, week (default) or month - the view shown when the skin starts. The view picked
;  with the switcher in the toolbar is saved in Private.inc and wins over this value.
View=week

;  AllDayRows: rows of all-day events and tasks shown above the hours (1-10, default 3).
;  A busier day ends with "+N more": click it to show every item, then the arrow at the
;  left of the row to collapse it again. A day that still does not fit scrolls with the mouse wheel.
AllDayRows=3

;  AllDayRatio: maximum share of the height the all-day section can take when expanded
;  (0.3-0.8, default 0.55). At 0.55 a medium window can expand up to the full 10 rows.
AllDayRatio=0.55

;  ShowToolbar=1: shows the top toolbar (Today button, navigation arrows, month, week badge, sync status,
;  view switcher)
ShowToolbar=1

;  ZPos: window position of the skin (applied on every refresh).
;   -2 = On Desktop (recommended): always visible on the desktop. While Windows is in
;        "Show desktop" mode Rainmeter keeps it above other windows; KeepDialogsOnTop
;        (below) moves it under any window or dialog you open.
;   -1 = Bottom: never covers dialogs, but in "Show desktop" mode (Win+D, and on recent
;        Windows 11 builds often just after unlocking or clicking the desktop) the skin
;        falls behind the desktop and disappears until "Refresh all".
;    0 = Normal, 1 = Topmost, 2 = Always on top.
ZPos=-2

;  KeepDialogsOnTop=1: with ZPos=-2, windows and dialogs you open (e.g. "Empty Recycle Bin")
;  always appear above the calendar, even in "Show desktop" mode. This is done by a tiny
;  helper (@Resources\ZOrder, built on first load with the C# compiler included in Windows)
;  that closes by itself with Rainmeter. Set to 0 to turn it off: the helper still runs, to
;  keep what you type in the cards when you click Save or another field instead of Enter.
KeepDialogsOnTop=1

; ---------------------------------------------------------------------
;  4) APPEARANCE & STYLING
; ---------------------------------------------------------------------
FontFace=Segoe UI
FontSize=9
TitleFontSize=16
EventRadius=5
BgRadius=16

;  Seeing the wallpaper
;  BgOpacity: opacity of the calendar's background in % while you use it (the mouse over it),
;  0-100; 100 = opaque. Events, cards and texts always stay opaque.
BgOpacity=100
;  IdleBgOpacity: the same while the mouse is away (after IdleSeconds): lower it to see the
;  wallpaper through the background. Empty = as BgOpacity.
IdleBgOpacity=90
;  IdleOpacity: how visible the whole skin stays while the mouse is away from it, in % (10-100;
;  100 = always fully visible). It fades IdleSeconds after the mouse leaves the skin, and is fully
;  visible again as soon as the mouse is over it (not while a card is open).
IdleOpacity=60
IdleSeconds=3
;  ShowMinimizeButton=1: the button at the right end of the toolbar minimizes the calendar to a
;  small tile (the right-click menu has "Minimize" too). The tile shows today's date and the next
;  events; click it to open the calendar again where it was, drag it to move it.
;  0 = no button (the menu item stays).
ShowMinimizeButton=1
;  ShowOverdueButton=1: when tasks of past days are not completed, a button in the toolbar brings
;  them all to today ("Move to today (3)"), with Undo. 0 = no button (the right-click menu has it too).
ShowOverdueButton=1
;  AutoMoveOverdue=1: automatically moves unfinished tasks of past days to today (at startup
;  and after midnight) without clicking the "Move to today" button. 0 = manual (default).
AutoMoveOverdue=0
;  TaskPriority=1: enables priority levels (high / medium) on tasks, stored as [P1]/[P2] at the
;  end of the task's notes (Google Tasks has no native priority field). 0 = off.
TaskPriority=1
;  TaskLocation=1: enables a location field on tasks, stored as [L: <place>] at the end of the
;  task's notes (Google Tasks has no native location field). 0 = off.
TaskLocation=1
;  Countdown: shows a pill in the toolbar with the days left until a target date (e.g. an exam).
;  You can also set or remove it with one click from any event/task's details card ("Countdown")
;  or from the Search / Go to date card (📌). Click the pill to jump to that date, middle-click
;  it to remove the countdown.
;  CountdownDate: YYYY-MM-DD or DD/MM/YYYY (e.g. 2027-06-15). Empty = no countdown.
CountdownDate=
;  CountdownTitle: optional label shown in the pill (e.g. Esame Analisi 1).
CountdownTitle=
;  ShowNextEvent=1: shows a pill in the toolbar when a timed event today starts within
;  NextEventMinutes (or just started). Click for details; middle-click to open its link.
ShowNextEvent=1
;  NextEventMinutes: lookahead window in minutes for the toolbar next-event pill (5-240, default 60).
NextEventMinutes=60
;  ReminderMinutes: shows a discrete Windows notification this many minutes before an upcoming
;  timed event (via @Resources\ZOrder; 0 = off, 1-60, default 10).
ReminderMinutes=10
;  CompletedTasks: what each day shows of its completed tasks.
;   count  = one line, "✓ 3 completed": rest the mouse on it to read the titles, click it to see the
;            tasks in that day (and reopen one), click it again to fold them. On a day too busy for
;            it, "+5 more · ✓ 3" says the same, and the month's line opens the day.
;   titles = every task on its own line, struck through, after the open ones.
;   hide   = nothing: only the tasks still to do.
CompletedTasks=count
;  ShowTaskList: how each task on the calendar shows which Google Tasks list it belongs to
;  (tasks in your default list, "My Tasks" / "Le mie attività", are left as they are).
;   short = a short code before the title ("○ GAL · Studiare Lezione 15", "○ AM1-2P · Studiare
;           Lezione 15"; a short list name like "Sport" or "Salute" stays as it is).
;   full  = the full name of the list ("○ Geometria ed Algebra Lineare · Studiare Lezione 15").
;   hide  = only the task's title (the tooltip and the details card still show the list).
ShowTaskList=short
;  MiniEvents: how many of the next events (today's, then tomorrow's) the tile lists (0-5).
MiniEvents=3
;  HideEmptyHours=1: the day, 3-day and week views show only the hours from the first event to the
;  last one (and the current hour), so the calendar is shorter (never below its smallest size,
;  440 pixels high). Scrolling the hours shows all of them again, until "Today" or "Reset scroll".
;  0 = always StartHour-EndHour.
HideEmptyHours=1

;  Colors: R,G,B,A (0-255) format or hex RRGGBB / RRGGBBAA.
;  Event colors for calendars 1 to 6 (defaults from Google Calendar: Peacock, Basil, Grape,
;  Tangerine, Lavender, Graphite)
EventColor1=3,155,229,255
EventColor2=11,128,67,255
EventColor3=142,36,170,255
EventColor4=244,81,30,255
EventColor5=121,134,203,255
EventColor6=97,97,97,255

;  Past events and completed tasks: how much their color fades into the background
;  (0 = no fade, 1 = invisible; 0.7 = pale like Google Calendar, with PastTextColor text)
PastFade=0.7

;  Invitations you declined: 1 = show them outlined (like Google Calendar), 0 = hide them.
;  Your address is detected from the Google iCal URL; for other providers set MyEmail
;  in Private.inc (right-click the skin > "Calendar addresses").
ShowDeclined=1

;  ClickAction: what a left click on an event or task opens.
;   card     = its details in the skin, as the right click (edit, delete, complete, and
;              the buttons to open it in Google Calendar or open its link); the middle
;              click opens it in Google Calendar.
;   calendar = the event in Google Calendar (a task: its day); the middle click opens
;              the event's link (Meet, Zoom, Teams...) when it has one.
;   link     = the event's link when it has one, otherwise Google Calendar; the middle
;              click opens Google Calendar.
ClickAction=card

;  Creating items from the skin (click an empty spot, or + in the toolbar; README: "Creating
;  and editing"). It needs tools\GoogleTasksFeed.gs in one of the calendar slots.
;  CreateCalendar: the calendar new events go to (the card can pick another for one event).
;  Empty (default) = your primary calendar; or a calendar id as it appears in its iCal address
;  (e.g. abc123@group.calendar.google.com).
CreateCalendar=
;  TaskList: the Google Tasks list new tasks go to (the card can pick another for one task).
;  @default (default) = "My Tasks"; or a list id (X-WC-LIST in the tasks feed).
TaskList=@default

;  ClickToCreate=1: a click on an empty spot of the hours, of the all-day row or on a day number
;  opens the card to create an event or a task. 0 = those spots do nothing (the + button and the
;  right-click details still work).
ClickToCreate=1

;  ShowCreateButton=1: shows the + button in the toolbar (create an event today). 0 = hidden.
ShowCreateButton=1

;  DragToMove=1: press and drag an event or a task to move it to another time or day.
;  0 = nothing can be dragged (a click still opens the item).
DragToMove=1

;  RightClickCard=1: a right click on an event or a task shows its details (edit, delete,
;  complete). 0 = the right click shows the skin's menu, as on the rest of the skin.
RightClickCard=1

;  UndoSeconds: how long the "Undo" bar stays after deleting an item; the deletion goes to
;  Google only after this time (2-60 seconds, default 8).
UndoSeconds=8

;  NewEventMinutes: length of a new event created with a click or with + (15-minute steps,
;  default 60).
NewEventMinutes=60

;  PlaceSuggestions=1: while you type the place of an event, a list under it suggests addresses
;  and places, as in Google Calendar (click one, or Up / Down and Enter; Esc hides the list).
;  They come from OpenStreetMap through the free Photon service (photon.komoot.io): what you type
;  in the place box is sent there, nothing else. 0 = off (nothing is sent).
PlaceSuggestions=1
;  PlaceSearchNear: where places are looked for first. Empty (default) = the town most of your
;  events' addresses are in (else your Windows country); or a town (Milano) or coordinates
;  (45.4642,9.19).
PlaceSearchNear=

;  Theme: light or dark (Google Calendar Material 3 colors).
Theme=light

;  Optional custom colors: uncomment a line to override the theme color.
;  SelBgColor / SelTextColor: the selected view in the toolbar switcher.
; BgColor=255,255,255,255
; GridColor=224,227,231,255
; DayNumColor=31,31,31,255
; MutedColor=116,119,117,255
; TodayColor=11,87,208,255
; TodayTextColor=255,255,255,255
; NowColor=234,67,53,255
; EventTextColor=255,255,255,255
; PastTextColor=60,64,67,200
; BadgeBgColor=239,241,241,255
; BadgeTextColor=68,71,70,255
; BorderColor=218,220,224,255
; SelBgColor=211,227,253,255
; SelTextColor=4,30,73,255
