/**
 * WeeklyCalendar - publishes your Google Tasks as an iCal (.ics) feed.
 *
 * Google Calendar's iCal addresses never include tasks, so this small Google Apps
 * Script reads them with your account and serves them at a private web address that
 * the skin downloads like any other calendar. Setup: README, "Showing Google Tasks".
 *
 * Tasks with a due date become all-day entries (the Tasks API only stores the date,
 * not the time). Completed tasks are marked with X-WC-TASK:COMPLETED.
 *
 * The same address also marks a task completed or not completed when the skin's
 * circle / check mark is clicked: ?action=complete|reopen&list=<list id>&task=<task id>,
 * and moves it to another day when it is dragged there:
 * ?action=move&list=<list id>&task=<task id>&due=YYYY-MM-DD (README, "Completing tasks").
 *
 * It also creates, edits and deletes tasks and Google Calendar events for the skin's
 * cards (README, "Creating and editing"); events need the advanced "Google Calendar API"
 * service:
 *   ?action=createtask&list=..&title=..&due=YYYY-MM-DD[&notes=..]                -> OK <task id>
 *   ?action=edittask&list=..&task=..[&title=..][&due=YYYY-MM-DD][&notes=..]      -> OK
 *   ?action=movetask&list=..&task=..&tolist=<list id>        (to another list)    -> OK <task id>
 *   ?action=deletetask&list=..&task=..                                           -> OK
 *   ?action=createevent&cal=..&title=..&start=<UTC>&end=<UTC>[&location=..][&desc=..][&rrule=..][&color=<1..11>]
 *                      (or &date=YYYY-MM-DD&days=N for an all-day event)       -> OK <iCal UID>
 *   ?action=editevent|moveevent&cal=..&uid=<iCal UID>[&orig=..][&scope=all|following][&title=..]
 *                      [&location=..][&desc=..][&start=..&end=..|&date=..&days=..]
 *                      [&rrule=..][&tocal=<calendar id>][&color=<1..11 or empty>]
 *   ?action=deleteevent&cal=..&uid=..[&orig=..]&scope=one|following|all
 * "orig" is the original start of one occurrence of a recurring event (UTC, or the date
 * of an all-day event). "rrule" is FREQ=DAILY|WEEKLY|MONTHLY|YEARLY, optionally with
 * ;INTERVAL=<1..99>, ;BYDAY=MO,TU,..., ;BYMONTH=<month>, ;BYMONTHDAY=<day> and
 * ;UNTIL=<YYYYMMDD[THHMMSSZ]>. An edit with scope=all changes the whole series; scope=following
 * splits the series at orig (truncating the old series with UNTIL and creating the updated series
 * from orig onward, returning "OK <new iCal UID>"). A new rrule (empty: the event no longer repeats)
 * or tocal (it moves to that calendar) is for a non-recurring event, scope=all, or scope=following.
 * An empty notes, location, desc or color clears it. Every answer is "OK ..." or "ERROR <reason>".
 *
 * The tasks feed also lists every task list (X-WC-LIST;ID=<id>:<title>, DEFAULT=1 for
 * "My Tasks") and any per-event Google Calendar color (X-WC-ECOLOR;UID=<iCal UID>:<1..11>),
 * so the skin can offer and draw them.
 *
 * The same address with ?feed=birthdays publishes the birthdays of your contacts, which
 * Google Calendar's iCal address leaves out (README, "Birthdays").
 *
 * Optional protection: with the script property WRITE_TOKEN set (Project Settings >
 * Script properties), every change needs &token=<that value> (TasksToken in the skin's
 * Private.inc). Reading the feed does not.
 */

var DAYS_BACK = 60;    // completed/overdue tasks older than this are left out
var DAYS_AHEAD = 400;  // and so are tasks due further ahead than this

var WRITE_ACTIONS = {
  complete: 1, reopen: 1, move: 1, createtask: 1, edittask: 1, movetask: 1, deletetask: 1,
  createevent: 1, editevent: 1, moveevent: 1, deleteevent: 1
};

function doGet(e) {
  var p = (e && e.parameter) || {};
  if (WRITE_ACTIONS[p.action]) {
    return ContentService.createTextOutput(write(p));
  }
  var feed = p.feed === 'birthdays' ? buildBirthdays() : buildFeed();
  return ContentService.createTextOutput(feed).setMimeType(ContentService.MimeType.ICAL);
}

// A change asked by the skin: "OK [id]" or "ERROR <reason>"
function write(p) {
  var token = PropertiesService.getScriptProperties().getProperty('WRITE_TOKEN');
  if (token && p.token !== token) return 'ERROR bad token';
  switch (p.action) {
    case 'complete': case 'reopen': return setCompleted(p.list, p.task, p.action === 'complete');
    case 'move': return moveTask(p.list, p.task, p.due);
    case 'createtask': return createTask(p);
    case 'edittask': return editTask(p);
    case 'movetask': return moveTaskToList(p);
    case 'deletetask': return deleteTask(p);
    case 'createevent': return createEvent(p);
    case 'editevent': case 'moveevent': return editEvent(p);
    case 'deleteevent': return deleteEvent(p);
  }
  return 'ERROR unknown action';
}

// Answers "OK", or "ERROR <reason>" (the skin then shows the task as it was)
function setCompleted(listId, taskId, done) {
  if (!listId || !taskId) return 'ERROR missing list or task';
  try {
    // "completed" holds the completion time: it must be cleared to reopen a task
    Tasks.Tasks.patch(done ? { status: 'completed' } : { status: 'needsAction', completed: null },
                      listId, taskId);
    return 'OK';
  } catch (err) {
    return 'ERROR ' + err.message;
  }
}

// New due date (YYYY-MM-DD). The Tasks API stores only the date: it is midnight UTC
// of that day, as in the feed above.
function moveTask(listId, taskId, due) {
  if (!listId || !taskId) return 'ERROR missing list or task';
  if (!/^\d{4}-\d{2}-\d{2}$/.test(due || '')) return 'ERROR bad date';
  try {
    Tasks.Tasks.patch({ due: due + 'T00:00:00.000Z' }, listId, taskId);
    return 'OK';
  } catch (err) {
    return 'ERROR ' + err.message;
  }
}

var DATE = /^\d{4}-\d{2}-\d{2}$/;
var UTC_TIME = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?Z$/;

// A character that shows something (not a blank, a zero-width or format character, a filler)
var VISIBLE = /[^\s\u0000-\u001f\u007f-\u009f\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180e\u2000-\u200f\u2028-\u202f\u205f-\u206f\u2800\u3000\u3164\ufe00-\ufe0f\ufeff\uffa0]/;

function badTitle(title) {
  return !title || title.length > 500 || !VISIBLE.test(title);
}

// Notes, places and descriptions: optional, "" clears them
function badText(s) {
  return s !== undefined && s.length > 4000;
}

// A repeat rule the skin offers: FREQ=..., optionally ;INTERVAL=..., ;BYDAY=..., ;BYMONTH=..., ;BYMONTHDAY=..., ;UNTIL=...
var RRULE = /^FREQ=(DAILY|WEEKLY|MONTHLY|YEARLY)(;INTERVAL=([1-9]|[1-9]\d))?(;BYDAY=(MO|TU|WE|TH|FR|SA|SU)(,(MO|TU|WE|TH|FR|SA|SU))*)?(;BYMONTH=([1-9]|1[0-2]))?(;BYMONTHDAY=([1-9]|[12]\d|3[01]))?(;UNTIL=(\d{8}(T\d{6}Z)?))?$/;

// Normalizes UNTIL format to match event kind (DATE for all-day, UTC DATE-TIME for timed)
// and drops redundant INTERVAL=1
function normalizeRRule(rrule, isAllDay) {
  var parts = rrule.split(';').filter(function (part) {
    return part && !/^INTERVAL=1$/i.test(part);
  }).map(function (part) {
    var m = /^UNTIL=(\d{8})(T\d{6}Z)?$/i.exec(part);
    if (!m) return part;
    return isAllDay ? ('UNTIL=' + m[1]) : ('UNTIL=' + m[1] + (m[2] || 'T235959Z'));
  });
  return parts.join(';');
}

function truncateRecurrence(rec, untilStr) {
  var hasRrule = false;
  var out = rec.map(function (line) {
    if (!/^RRULE:/i.test(line)) return line;
    hasRrule = true;
    var parts = line.slice(6).split(';').filter(function (part) {
      return part && !/^(UNTIL|COUNT)=/i.test(part);
    });
    parts.push('UNTIL=' + untilStr);
    return 'RRULE:' + parts.join(';');
  });
  return hasRrule ? out : null;
}

// Google Calendar's 11 event colors (colorId '1'..'11')
var COLOR_ID = /^([1-9]|1[01])$/;

// Day after date (YYYY-MM-DD) plus n - 1 days: the exclusive end of an all-day event
function addDays(date, n) {
  return new Date(Date.parse(date + 'T00:00:00Z') + n * 86400000).toISOString().substring(0, 10);
}

function createTask(p) {
  if (badTitle(p.title)) return 'ERROR bad title';
  if (!DATE.test(p.due || '')) return 'ERROR bad date';
  if (badText(p.notes)) return 'ERROR notes too long';
  try {
    var t = Tasks.Tasks.insert({ title: p.title, notes: p.notes || undefined, due: p.due + 'T00:00:00.000Z' },
                               p.list || '@default');
    return 'OK ' + t.id;
  } catch (err) {
    return 'ERROR ' + err.message;
  }
}

// New title, due date and / or notes; omitted fields stay as they are
function editTask(p) {
  if (!p.list || !p.task) return 'ERROR missing list or task';
  var patch = {};
  if (p.title !== undefined) {
    if (badTitle(p.title)) return 'ERROR bad title';
    patch.title = p.title;
  }
  if (p.due !== undefined) {
    if (!DATE.test(p.due)) return 'ERROR bad date';
    patch.due = p.due + 'T00:00:00.000Z';
  }
  if (p.notes !== undefined) {
    if (badText(p.notes)) return 'ERROR notes too long';
    patch.notes = p.notes;
  }
  try {
    Tasks.Tasks.patch(patch, p.list, p.task);
    return 'OK';
  } catch (err) {
    return 'ERROR ' + err.message;
  }
}

// Moves a task to another list (tasks.move with destinationTasklist). Answers with its id
// there. Google refuses it for repeating tasks.
function moveTaskToList(p) {
  if (!p.list || !p.task || !p.tolist) return 'ERROR missing list or task';
  if (p.tolist === p.list) return 'OK ' + p.task;
  var t;
  try {
    t = Tasks.Tasks.move(p.list, p.task, { destinationTasklist: p.tolist });
  } catch (err) {
    return 'ERROR ' + err.message;
  }
  var id = (t && t.id) || p.task;
  // A service without destinationTasklist would only move it inside its own list
  try {
    Tasks.Tasks.get(p.tolist, id);
  } catch (err) {
    return 'ERROR the task stayed in its list: ' + err.message;
  }
  return 'OK ' + id;
}

function deleteTask(p) {
  if (!p.list || !p.task) return 'ERROR missing list or task';
  try {
    Tasks.Tasks.remove(p.list, p.task);
    return 'OK';
  } catch (err) {
    return 'ERROR ' + err.message;
  }
}

// Start and end of an event from the request: { start, end } in the Calendar API format,
// null when the request has no times, or a string with the error
function eventTimes(p) {
  if (p.date !== undefined) {
    var days = parseInt(p.days || '1', 10);
    if (!DATE.test(p.date) || !(days >= 1 && days <= 366)) return 'ERROR bad date';
    return { start: { date: p.date }, end: { date: addDays(p.date, days) } };
  }
  if (p.start === undefined && p.end === undefined) return null;
  if (!UTC_TIME.test(p.start || '') || !UTC_TIME.test(p.end || '')) return 'ERROR bad time';
  // (an event of no length, as Google allows, can keep it)
  if (Date.parse(p.end) < Date.parse(p.start)) return 'ERROR end before start';
  return { start: { dateTime: p.start }, end: { dateTime: p.end } };
}

function createEvent(p) {
  if (badTitle(p.title)) return 'ERROR bad title';
  if (badText(p.location) || badText(p.desc)) return 'ERROR text too long';
  if (p.rrule !== undefined && !RRULE.test(p.rrule)) return 'ERROR bad repeat';
  if (p.color !== undefined && p.color !== '' && !COLOR_ID.test(p.color)) return 'ERROR bad color';
  var times = eventTimes(p);
  if (!times) return 'ERROR bad time';
  if (typeof times === 'string') return times;
  var cal = p.cal || 'primary';
  var res = { summary: p.title, start: times.start, end: times.end };
  if (p.location) res.location = p.location;
  if (p.desc) res.description = p.desc;
  if (p.color) res.colorId = p.color;
  try {
    if (p.rrule) {
      res.recurrence = ['RRULE:' + normalizeRRule(p.rrule, !!times.start.date)];
      // Google repeats a timed event in a time zone, which it requires: the calendar's
      if (times.start.dateTime) {
        var tz = Calendar.Calendars.get(cal).timeZone;
        res.start.timeZone = tz;
        res.end.timeZone = tz;
      }
    }
    var ev = Calendar.Events.insert(res, cal);
    return 'OK ' + ev.iCalUID;
  } catch (err) {
    if (/not ?found/i.test(err.message)) return 'ERROR calendar not found';
    return 'ERROR ' + err.message;
  }
}

// The event the skin means: found by its iCal UID (Google may give imported events
// another id), then, for one occurrence of a recurring event, the instance whose original
// start is p.orig. Returns { series, target } or a string with the error.
function findEvent(p) {
  if (!p.uid) return 'ERROR missing uid';
  var cal = p.cal || 'primary';
  var items = Calendar.Events.list(cal, { iCalUID: p.uid, showDeleted: false, maxResults: 5 }).items || [];
  var series = items.filter(function (x) { return !x.recurringEventId; })[0];
  if (!series) return 'ERROR event not found';
  if (!p.orig || !series.recurrence) return { series: series, target: series };
  var allDay = DATE.test(p.orig);
  var origMs = allDay ? null : Date.parse(p.orig);
  function matches(x) {
    var o = x.originalStartTime || {};
    return allDay ? o.date === p.orig : (o.dateTime !== undefined && Date.parse(o.dateTime) === origMs);
  }
  // The instance may have been moved anywhere: ask for it by its original start, then
  // look around that day
  var found = null;
  try {
    found = (Calendar.Events.instances(cal, series.id, { originalStart: p.orig, showDeleted: false }).items || [])
      .filter(matches)[0];
  } catch (err) {
    found = null; // e.g. a format of originalStart the API does not take: search instead
  }
  if (!found) {
    var at = allDay ? Date.parse(p.orig + 'T00:00:00Z') : origMs;
    found = (Calendar.Events.instances(cal, series.id, {
      timeMin: new Date(at - 8 * 86400000).toISOString(),
      timeMax: new Date(at + 9 * 86400000).toISOString(),
      showDeleted: false, maxResults: 250 }).items || []).filter(matches)[0];
  }
  if (!found) return 'ERROR occurrence not found';
  return { series: series, target: found };
}

// New title, place, description and / or times of an event, of one occurrence (orig),
// of this and following occurrences (scope=following), or of the whole series (scope=all);
// a new repeat (rrule) or calendar (tocal) of the event
function editEvent(p) {
  var patch = {};
  if (p.title !== undefined) {
    if (badTitle(p.title)) return 'ERROR bad title';
    patch.summary = p.title;
  }
  if (badText(p.location) || badText(p.desc)) return 'ERROR text too long';
  if (p.location !== undefined) patch.location = p.location;
  if (p.desc !== undefined) patch.description = p.desc;
  if (p.color !== undefined) {
    if (p.color !== '' && !COLOR_ID.test(p.color)) return 'ERROR bad color';
    patch.colorId = p.color ? p.color : null;
  }
  if (p.rrule !== undefined && p.rrule !== '' && !RRULE.test(p.rrule)) return 'ERROR bad repeat';
  // (Google keeps one occurrence apart only with its own times and texts)
  if ((p.rrule !== undefined || p.tocal) && p.orig && p.scope !== 'all' && p.scope !== 'following') {
    return 'ERROR change it in Google Calendar';
  }
  var times = eventTimes(p);
  if (typeof times === 'string') return times;
  var cal = p.cal || 'primary';
  try {
    if (p.scope === 'following') return editFollowing(p, patch, times, cal);
    var target;
    if (p.scope === 'all' && p.rrule !== '') {
      target = editSeries(p, patch, times);
      if (typeof target === 'string') return target;
    } else {
      // (a series that no longer repeats: the series itself, at the times of occurrence orig)
      var ev = findEvent(p.scope === 'all' ? { cal: p.cal, uid: p.uid } : p);
      if (typeof ev === 'string') return ev;
      target = ev.target;
      if (times) setTimes(patch, times, target);
      if (p.rrule !== undefined) setRepeat(patch, target, p.rrule, cal);
    }
    if (Object.keys(patch).length) Calendar.Events.patch(patch, cal, target.id);
    if (p.tocal && p.tocal !== cal) Calendar.Events.move(cal, target.id, p.tocal);
    return 'OK';
  } catch (err) {
    return 'ERROR ' + err.message;
  }
}

// New start and end of event ev in patch
function setTimes(patch, times, ev) {
  patch.start = times.start;
  patch.end = times.end;
  // From timed to all day or back: the patch keeps what it does not name, so the
  // other kind of time is cleared
  var wasAllDay = !!(ev.start && ev.start.date);
  if (times.start.date && !wasAllDay) {
    patch.start.dateTime = patch.end.dateTime = null;
    patch.start.timeZone = patch.end.timeZone = null;
  } else if (times.start.dateTime && wasAllDay) {
    patch.start.date = patch.end.date = null;
  }
}

// A new repeat of event ev ('': none) in patch. Google repeats a timed event in a time
// zone, which it requires: the event's own, or the calendar's.
function setRepeat(patch, ev, rrule, cal) {
  var st = patch.start || ev.start || {}, en = patch.end || ev.end || {};
  patch.recurrence = rrule ? ['RRULE:' + normalizeRRule(rrule, !!st.date)] : [];
  if (rrule && st.dateTime && !st.timeZone) {
    var tz = (ev.start && ev.start.timeZone) || Calendar.Calendars.get(cal).timeZone;
    patch.start = Object.assign({}, st, { timeZone: tz });
    patch.end = Object.assign({}, en, { timeZone: en.timeZone || tz });
  }
}

// Occurrence orig and every following occurrence: splits the series by inserting the updated
// series starting at orig (or its new times) and truncating the original series with UNTIL.
// When orig is the first occurrence (or the event does not repeat), edits the series in place.
function editFollowing(p, patch, times, cal) {
  var ev = findEvent({ cal: p.cal, uid: p.uid });
  if (typeof ev === 'string') return ev;
  var series = ev.series;
  if (!series.recurrence || !series.recurrence.length) {
    if (times) setTimes(patch, times, series);
    if (p.rrule !== undefined) setRepeat(patch, series, p.rrule, cal);
    if (Object.keys(patch).length) Calendar.Events.patch(patch, cal, series.id);
    if (p.tocal && p.tocal !== cal) Calendar.Events.move(cal, series.id, p.tocal);
    return 'OK';
  }
  if (!p.orig) return 'ERROR missing orig';
  var allDay = DATE.test(p.orig);
  if (!allDay && !UTC_TIME.test(p.orig)) return 'ERROR bad time';
  var origMs = allDay ? Date.parse(p.orig + 'T00:00:00Z') : Date.parse(p.orig);
  var st = series.start || {};
  var seriesAllDay = st.date ? true : (st.dateTime ? false : allDay);
  var startMs = st.date ? Date.parse(st.date + 'T00:00:00Z') : (st.dateTime ? Date.parse(st.dateTime) : NaN);
  if (!isNaN(startMs) && origMs <= startMs) {
    if (times) {
      setTimes(patch, times, series);
      if (p.rrule !== '' && times.start.dateTime && !patch.start.timeZone) {
        var tz0 = st.timeZone || Calendar.Calendars.get(cal).timeZone;
        patch.start = Object.assign({}, patch.start, { timeZone: tz0 });
        patch.end = Object.assign({}, patch.end, { timeZone: (series.end && series.end.timeZone) || tz0 });
      }
    }
    if (p.rrule !== undefined) setRepeat(patch, series, p.rrule, cal);
    if (Object.keys(patch).length) Calendar.Events.patch(patch, cal, series.id);
    if (p.tocal && p.tocal !== cal) Calendar.Events.move(cal, series.id, p.tocal);
    return 'OK';
  }
  var untilStr = seriesAllDay
    ? new Date(origMs - 86400000).toISOString().slice(0, 10).replace(/-/g, '')
    : new Date(origMs - 1000).toISOString().replace(/[-:]/g, '').replace(/\.\d+Z$/, 'Z');
  var truncated = truncateRecurrence(series.recurrence, untilStr);
  if (!truncated) return 'ERROR change it in Google Calendar';

  var newStart, newEnd;
  var tz = st.timeZone || (series.end && series.end.timeZone) || null;
  if (times) {
    newStart = Object.assign({}, times.start);
    newEnd = Object.assign({}, times.end);
  } else if (seriesAllDay) {
    var durDays = 1;
    if (st.date && series.end && series.end.date) {
      durDays = Math.max(1, Math.round((Date.parse(series.end.date + 'T00:00:00Z') - Date.parse(st.date + 'T00:00:00Z')) / 86400000));
    }
    var d0 = allDay ? p.orig : p.orig.slice(0, 10);
    newStart = { date: d0 };
    newEnd = { date: addDays(d0, durDays) };
  } else {
    var durMs = (st.dateTime && series.end && series.end.dateTime)
      ? Math.max(0, Date.parse(series.end.dateTime) - Date.parse(st.dateTime))
      : 3600000;
    newStart = { dateTime: p.orig };
    newEnd = { dateTime: new Date(origMs + durMs).toISOString() };
  }
  var newAllDay = !!newStart.date;
  var destCal = (p.tocal && p.tocal !== cal) ? p.tocal : cal;
  var newRes = {
    summary: patch.summary !== undefined ? patch.summary : (series.summary || ''),
    start: newStart,
    end: newEnd
  };
  var loc = patch.location !== undefined ? patch.location : series.location;
  if (loc) newRes.location = loc;
  var desc = patch.description !== undefined ? patch.description : series.description;
  if (desc) newRes.description = desc;
  var col = patch.colorId !== undefined ? patch.colorId : series.colorId;
  if (col) newRes.colorId = col;

  if (p.rrule === '') {
    // No longer repeats from this occurrence onward
  } else if (p.rrule) {
    newRes.recurrence = ['RRULE:' + normalizeRRule(p.rrule, newAllDay)];
  } else {
    var rruleLine = series.recurrence.filter(function (l) { return /^RRULE:/i.test(l); })[0];
    if (rruleLine) {
      var parts = rruleLine.slice(6).split(';').filter(Boolean);
      var countPart = parts.filter(function (x) { return /^COUNT=/i.test(x); })[0];
      if (countPart) {
        var totalCount = parseInt(countPart.slice(6), 10);
        var pastCount = 0;
        try {
          var prevInst = allPages(function (args) {
            args.timeMax = allDay ? (p.orig + 'T00:00:00Z') : p.orig;
            args.showDeleted = true;
            args.maxResults = 2500;
            return Calendar.Events.instances(cal, series.id, args);
          });
          pastCount = prevInst.length;
        } catch (err) {
          pastCount = 1;
        }
        var rem = totalCount - pastCount;
        parts = parts.filter(function (x) { return !/^COUNT=/i.test(x); });
        if (rem > 1) {
          parts.push('COUNT=' + rem);
          newRes.recurrence = ['RRULE:' + normalizeRRule(parts.join(';'), newAllDay)];
        }
      } else {
        newRes.recurrence = ['RRULE:' + normalizeRRule(parts.join(';'), newAllDay)];
      }
    }
  }
  if (newRes.recurrence && newStart.dateTime) {
    if (!tz) tz = Calendar.Calendars.get(destCal).timeZone;
    newRes.start.timeZone = tz;
    newRes.end.timeZone = tz;
  }
  var created = Calendar.Events.insert(newRes, destCal);
  try {
    Calendar.Events.patch({ recurrence: truncated }, cal, series.id);
  } catch (err) {
    try { if (created && created.id) Calendar.Events.remove(destCal, created.id); } catch (e2) {}
    throw err;
  }
  return created && created.iCalUID ? ('OK ' + created.iCalUID) : 'OK';
}

// Every occurrence of a recurring event: title, place, description, the time of day and
// the repeat (in patch). The new start and end of occurrence orig (the same day) move the
// series as much. Returns the series, or a string with the error.
function editSeries(p, patch, times) {
  var ev = findEvent({ cal: p.cal, uid: p.uid });
  if (typeof ev === 'string') return ev;
  var series = ev.series;
  if (times) {
    var st = series.start || {}, en = series.end || {};
    if (times.start.date || !st.dateTime || !UTC_TIME.test(p.orig || '')) return 'ERROR change it in Google Calendar';
    var shift = Date.parse(p.start) - Date.parse(p.orig);
    if (Math.abs(shift) >= 86400000) return 'ERROR bad time';
    var s = Date.parse(st.dateTime) + shift;
    var len = Date.parse(p.end) - Date.parse(p.start);
    patch.start = { dateTime: new Date(s).toISOString(), timeZone: st.timeZone };
    patch.end = { dateTime: new Date(s + len).toISOString(), timeZone: en.timeZone || st.timeZone };
  }
  if (p.rrule) setRepeat(patch, series, p.rrule, p.cal || 'primary');
  return series;
}

// scope=one: the event, or only occurrence orig of a recurring one;
// scope=following: occurrence orig and every following one (by setting UNTIL on the series,
// or removing the series when orig is its first occurrence);
// scope=all: the whole series
function deleteEvent(p) {
  try {
    var cal = p.cal || 'primary';
    if (p.scope === 'following') return deleteFollowing(p, cal);
    var ev = findEvent(p.scope === 'all' ? { cal: p.cal, uid: p.uid } : p);
    if (typeof ev === 'string') return ev;
    Calendar.Events.remove(cal, ev.target.id);
    return 'OK';
  } catch (err) {
    return 'ERROR ' + err.message;
  }
}

function deleteFollowing(p, cal) {
  var ev = findEvent({ cal: p.cal, uid: p.uid });
  if (typeof ev === 'string') return ev;
  var series = ev.series;
  if (!series.recurrence || !series.recurrence.length) {
    Calendar.Events.remove(cal, series.id);
    return 'OK';
  }
  if (!p.orig) return 'ERROR missing orig';
  var allDay = DATE.test(p.orig);
  if (!allDay && !UTC_TIME.test(p.orig)) return 'ERROR bad time';
  var origMs = allDay ? Date.parse(p.orig + 'T00:00:00Z') : Date.parse(p.orig);
  var st = series.start || {};
  var seriesAllDay = st.date ? true : (st.dateTime ? false : allDay);
  var startMs = st.date ? Date.parse(st.date + 'T00:00:00Z') : (st.dateTime ? Date.parse(st.dateTime) : NaN);
  if (!isNaN(startMs) && origMs <= startMs) {
    Calendar.Events.remove(cal, series.id);
    return 'OK';
  }
  var untilStr = seriesAllDay
    ? new Date(origMs - 86400000).toISOString().slice(0, 10).replace(/-/g, '')
    : new Date(origMs - 1000).toISOString().replace(/[-:]/g, '').replace(/\.\d+Z$/, 'Z');
  var rec = truncateRecurrence(series.recurrence, untilStr);
  if (!rec) return 'ERROR change it in Google Calendar';
  Calendar.Events.patch({ recurrence: rec }, cal, series.id);
  return 'OK';
}

// Run this once from the editor (Run > test) to grant access and preview the feed.
function test() {
  Logger.log(buildFeed().slice(0, 2000));
}

// Run this from the editor (Run > authorize) if the skin says "allow editing tasks":
// Google asks again for access to your tasks, then a change that leaves a task as it
// is checks that the script may now edit them.
function authorize() {
  var lists = Tasks.Tasklists.list({ maxResults: 1 }).items || [];
  var tasks = lists.length ? (Tasks.Tasks.list(lists[0].id, { maxResults: 1 }).items || []) : [];
  if (!tasks.length) {
    Logger.log('No task to check with: create one, then run authorize again.');
  } else {
    Tasks.Tasks.patch({ status: tasks[0].status }, lists[0].id, tasks[0].id);
    Logger.log('OK: the skin can now mark tasks completed. Deploy a new version if you have not yet.');
  }
  // Creating and changing events from the skin needs the Google Calendar API service
  if (typeof Calendar === 'undefined') {
    Logger.log('To create and change events from the skin, add the Google Calendar API service ' +
               '(+ next to Services), then run authorize again.');
    return;
  }
  Calendar.Calendars.get('primary');
  Logger.log('OK: the skin can now change your calendar too.');
}

function buildFeed() {
  var now = new Date();
  var stamp = Utilities.formatDate(now, 'UTC', "yyyyMMdd'T'HHmmss'Z'");
  var dueMin = new Date(now.getTime() - DAYS_BACK * 86400000).toISOString();
  var dueMax = new Date(now.getTime() + DAYS_AHEAD * 86400000).toISOString();
  // X-WC-VERSION: what this script can do (2: lists, notes, places, descriptions, repeats;
  // 3: a new repeat or calendar of an event; 4: per-event Google Calendar colors;
  // 5: delete this and following occurrences of a recurring event;
  // 6: edit this and following occurrences, custom INTERVAL/UNTIL repeats, multi-calendar colors)
  var out = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//WeeklyCalendar//Google Tasks//EN',
             'CALSCALE:GREGORIAN', 'X-WR-CALNAME:Google Tasks', 'X-WC-VERSION:6'];

  // Per-event colors set in Google Calendar (which Google's iCal address omits), across all
  // readable calendars (excluding holiday / contacts birthday calendars)
  if (typeof Calendar !== 'undefined') {
    try {
      var calIds = ['primary'];
      if (Calendar.CalendarList && Calendar.CalendarList.list) {
        try {
          var cals = allPages(function (args) {
            args.minAccessRole = 'reader';
            args.maxResults = 250;
            return Calendar.CalendarList.list(args);
          });
          var seenCal = {};
          calIds = [];
          cals.forEach(function (c) {
            if (!c.id || c.deleted) return;
            if (/#(holiday|contacts)@group\.v\.calendar\.google\.com$/i.test(c.id)) return;
            var cid = c.primary ? 'primary' : c.id;
            if (!seenCal[cid]) { seenCal[cid] = true; calIds.push(cid); }
          });
          if (!calIds.length) calIds = ['primary'];
        } catch (err) {
          calIds = ['primary'];
        }
      }
      var seenCol = {};
      calIds.forEach(function (calId) {
        try {
          var evs = allPages(function (args) {
            args.timeMin = dueMin;
            args.timeMax = dueMax;
            args.singleEvents = false;
            args.showDeleted = false;
            args.maxResults = 2500;
            return Calendar.Events.list(calId, args);
          });
          evs.forEach(function (ev) {
            if (!ev.colorId || !ev.iCalUID || ev.status === 'cancelled') return;
            var orig = '';
            if (ev.recurringEventId && ev.originalStartTime) {
              var o = ev.originalStartTime;
              if (o.date) {
                orig = ';ORIG=' + o.date;
              } else if (o.dateTime) {
                var ms = Date.parse(o.dateTime);
                if (!isNaN(ms)) orig = ';ORIG=' + new Date(ms).toISOString().replace(/\.\d+Z$/, 'Z');
              }
            }
            var line = 'X-WC-ECOLOR;UID=' + ev.iCalUID + orig + ':' + ev.colorId;
            if (!seenCol[line]) { seenCol[line] = true; out.push(line); }
          });
        } catch (err) {
          // Skip unreadable calendar
        }
      });
    } catch (err) {
      // Calendar API not yet authorized or unavailable: tasks still work
    }
  }

  var lists = allPages(function (args) {
    args.maxResults = 100;
    return Tasks.Tasklists.list(args);
  });
  // Every list, for the skin's list picker (even lists without dated tasks); DEFAULT=1
  // marks "My Tasks" (none is marked if Google does not say which it is)
  var def = null;
  try {
    def = Tasks.Tasklists.get('@default').id;
  } catch (err) {
    // the skin then shows "@default" as "My Tasks" by name
  }
  lists.forEach(function (list) {
    out.push('X-WC-LIST;ID=' + list.id + (list.id === def ? ';DEFAULT=1' : '') + ':' + esc(list.title || ''));
  });
  lists.forEach(function (list) {
    var tasks = allPages(function (args) {
      args.showCompleted = true;
      args.showHidden = true;    // tasks completed in the Google apps are "hidden"
      args.showDeleted = false;
      args.dueMin = dueMin;
      args.dueMax = dueMax;
      args.maxResults = 100;
      return Tasks.Tasks.list(list.id, args);
    });
    tasks.forEach(function (t) {
      if (!t.due || t.deleted) return;
      out.push('BEGIN:VEVENT',
               'UID:' + t.id + '@tasks.google.com',
               'DTSTAMP:' + stamp,
               // "due" is midnight UTC of the chosen day: its date part is the day itself
               'DTSTART;VALUE=DATE:' + t.due.substring(0, 10).replace(/-/g, ''),
               'SUMMARY:' + esc(t.title || ''),
               'CATEGORIES:' + esc(list.title || 'Tasks'),
               'X-WC-TASK:' + (t.status === 'completed' ? 'COMPLETED' : 'NEEDS-ACTION'),
               // used by the skin to mark the task (un)completed
               'X-WC-TASKLIST:' + list.id,
               'X-WC-TASKID:' + t.id);
      if (t.notes) out.push('DESCRIPTION:' + esc(t.notes));
      out.push('END:VEVENT');
    });
  });

  out.push('END:VCALENDAR');
  return out.join('\r\n') + '\r\n';
}

// The birthdays of your contacts (?feed=birthdays): Google Calendar keeps them as
// recurring "birthday" events of your primary calendar (annual RRULE) but leaves them
// out of its iCal address. Needs the Google Calendar API service (README, "Birthdays").
function buildBirthdays() {
  if (typeof Calendar === 'undefined') {
    return 'ERROR add the Google Calendar API service to the Tasks script (README, "Birthdays")';
  }
  var now = new Date();
  var stamp = Utilities.formatDate(now, 'UTC', "yyyyMMdd'T'HHmmss'Z'");
  var items;
  try {
    items = allPages(function (args) {
      args.eventTypes = ['birthday'];
      args.singleEvents = false; // keep each birthday's RRULE so every past and future year shows
      args.showDeleted = false;
      args.maxResults = 2500;
      return Calendar.Events.list('primary', args);
    });
  } catch (err) {
    return 'ERROR ' + err.message;
  }
  var out = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//WeeklyCalendar//Birthdays//EN',
             'CALSCALE:GREGORIAN', 'X-WR-CALNAME:Birthdays'];
  items.forEach(function (ev) {
    if (ev.status === 'cancelled' || !ev.start || !ev.start.date) return;
    var uid = (ev.recurringEventId || ev.id) + '@birthdays.google.com';
    out.push('BEGIN:VEVENT',
             'UID:' + uid,
             'DTSTAMP:' + stamp,
             'DTSTART;VALUE=DATE:' + ev.start.date.replace(/-/g, ''));
    if (ev.end && ev.end.date) out.push('DTEND;VALUE=DATE:' + ev.end.date.replace(/-/g, ''));
    if (ev.recurringEventId && ev.originalStartTime && ev.originalStartTime.date) {
      out.push('RECURRENCE-ID;VALUE=DATE:' + ev.originalStartTime.date.replace(/-/g, ''));
    } else if (ev.recurrence && ev.recurrence.length) {
      ev.recurrence.forEach(function (line) {
        var s = String(line).replace(/[\r\n]+/g, '');
        if (/^(RRULE|RDATE|EXDATE)[;:]/i.test(s)) out.push(s);
      });
    }
    out.push('SUMMARY:' + esc(ev.summary || ''));
    if (ev.htmlLink) out.push('URL:' + ev.htmlLink);  // a click opens it in Google Calendar
    out.push('END:VEVENT');
  });
  out.push('END:VCALENDAR');
  return out.join('\r\n') + '\r\n';
}

// Collects every page of a Tasks API list call
function allPages(fetch) {
  var items = [], token = null;
  do {
    var args = {};
    if (token) args.pageToken = token;
    var page = fetch(args);
    items = items.concat(page.items || []);
    token = page.nextPageToken;
  } while (token);
  return items;
}

// iCalendar TEXT escaping (RFC 5545 3.3.11)
function esc(s) {
  return String(s).replace(/\\/g, '\\\\').replace(/;/g, '\\;').replace(/,/g, '\\,')
                  .replace(/\r?\n/g, '\\n');
}
