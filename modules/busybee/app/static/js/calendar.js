// Calendar page: FullCalendar, the add/edit/delete dialog and the side panel.
// Times from the API are London wall-clock strings without an offset
// (e.g. "2026-12-01T10:00:00"), so they display the same on any computer.
document.addEventListener('DOMContentLoaded', () => {
  'use strict'

  const $ = (id) => document.getElementById(id)
  const status = $('status')
  const dialog = $('event-dialog')
  const form = $('event-form')
  const fields = {
    title: $('event-title'),
    category: $('event-category'),
    start: $('event-start'),
    end: $('event-end'),
    notes: $('event-notes'),
  }
  const formError = $('event-form-error')
  const saveButton = $('event-save')
  const cancelButton = $('event-cancel')
  const deleteButton = $('event-delete')
  const actions = $('event-actions')
  const deleteConfirm = $('delete-confirm')

  let editing = null // the event record being edited, or null when adding
  let opener = null // element to return focus to when the dialog closes

  // ---- Formatting -------------------------------------------------------

  const pad = (n) => String(n).padStart(2, '0')
  const toDateParam = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
  const toInputValue = (d) => `${toDateParam(d)}T${pad(d.getHours())}:${pad(d.getMinutes())}`

  const parseLocal = (iso) => {
    const [datePart, timePart = '00:00'] = iso.split('T')
    const [y, m, d] = datePart.split('-').map(Number)
    const [h, min] = timePart.split(':').map(Number)
    return new Date(y, m - 1, d, h, min)
  }

  const dayFormat = new Intl.DateTimeFormat('en-GB', {
    weekday: 'short', day: 'numeric', month: 'short',
  })
  const formatDay = (iso) => dayFormat.format(parseLocal(iso))
  const formatTime = (iso) => iso.slice(11, 16)
  const formatRange = (start, end) => `${formatTime(start)}–${formatTime(end)}`

  const formatMinutes = (total) => {
    const hours = Math.floor(total / 60)
    const minutes = total % 60
    const parts = []
    if (hours) parts.push(`${hours} h`)
    if (minutes) parts.push(`${minutes} min`)
    return parts.join(' ') || '0 min'
  }

  const el = (tag, className, text) => {
    const node = document.createElement(tag)
    if (className) node.className = className
    if (text !== undefined) node.textContent = text
    return node
  }

  const announce = (message, isError = false) => {
    status.textContent = message
    status.classList.toggle('is-error', isError)
  }

  // ---- API --------------------------------------------------------------

  const api = async (method, url, body) => {
    const options = { method, headers: { Accept: 'application/json' } }
    if (body !== undefined) {
      options.headers['Content-Type'] = 'application/json'
      options.body = JSON.stringify(body)
    }
    let response
    try {
      response = await fetch(url, options)
    } catch {
      throw new Error('Could not reach BusyBee. Check the server is running.')
    }
    if (response.status === 204) return null
    const data = await response.json().catch(() => ({}))
    if (!response.ok) throw new Error(data.error || 'Something went wrong. Please try again.')
    return data
  }

  // ---- Calendar ---------------------------------------------------------

  const toCalendarEvent = (record) => ({
    id: String(record.id),
    title: record.title,
    start: record.start,
    end: record.end,
    classNames: [`cat-${record.category}`],
    extendedProps: { record },
  })

  const loadEvents = async (info, success, failure) => {
    try {
      const url = `/api/events?start=${toDateParam(info.start)}&end=${toDateParam(info.end)}`
      success((await api('GET', url)).map(toCalendarEvent))
    } catch (error) {
      announce(error.message, true)
      failure(error)
    }
  }

  // Category label and icon are always shown as text, never colour alone.
  const renderEventContent = (arg) => {
    const record = arg.event.extendedProps.record
    const wrap = el('div', 'event-content')
    const label = el('span', 'event-label')
    label.append(el('span', '', record.category_icon), ` ${record.category_label}`)
    label.firstChild.setAttribute('aria-hidden', 'true')
    wrap.append(label)
    if (arg.timeText) wrap.append(el('span', 'event-time', arg.timeText))
    const title = record.read_only ? `${record.title} (read-only)` : record.title
    wrap.append(el('span', 'event-title', title))
    return { domNodes: [wrap] }
  }

  const calendar = new FullCalendar.Calendar($('calendar'), {
    initialView: 'timeGridWeek',
    // UK dates (23 Nov, 23/11) and Monday-first weeks, without loading a locale file.
    locales: [{ code: 'en-gb', week: { dow: 1, doy: 4 } }],
    locale: 'en-gb',
    headerToolbar: {
      left: 'prev,next today',
      center: 'title',
      right: 'timeGridDay,timeGridWeek,dayGridMonth',
    },
    buttonText: { today: 'Today', day: 'Day', week: 'Week', month: 'Month' },
    buttonHints: {
      prev: 'Previous $0',
      next: 'Next $0',
      today: 'Go to today',
    },
    viewHint: '$0 view',
    allDaySlot: false,
    nowIndicator: true,
    scrollTime: '08:00:00',
    contentHeight: 640,
    slotLabelFormat: { hour: '2-digit', minute: '2-digit', hour12: false },
    eventTimeFormat: { hour: '2-digit', minute: '2-digit', hour12: false },
    // No drag-and-drop: every change goes through the dialog's Save button.
    editable: false,
    selectable: true,
    eventInteractive: true, // events are focusable and open with Enter
    eventDisplay: 'block',
    events: loadEvents,
    eventContent: renderEventContent,
    eventClick: (info) => {
      info.jsEvent.preventDefault()
      openDialog(info.event.extendedProps.record, info.el)
    },
    select: (info) => {
      calendar.unselect()
      let { start, end } = info
      if (info.allDay) {
        // Month view selects whole days; start with a one-hour event at 09:00.
        start = new Date(start.getFullYear(), start.getMonth(), start.getDate(), 9)
        end = new Date(start.getTime() + 60 * 60 * 1000)
      }
      openDialog(null, $('add-event'), start, end)
    },
    datesSet: () => refreshSummary(),
  })

  // ---- Side panel -------------------------------------------------------

  const fillList = (list, items, emptyText) => {
    list.replaceChildren(...(items.length ? items : [el('li', 'muted', emptyText)]))
  }

  const renderFreeSlots = (summary) => {
    const byDay = new Map()
    for (const slot of summary.free_slots) {
      const day = slot.start.slice(0, 10)
      if (!byDay.has(day)) byDay.set(day, [])
      byDay.get(day).push(slot)
    }
    const items = []
    const day = parseLocal(summary.week_start)
    for (let i = 0; i < 7; i += 1) {
      const key = toDateParam(day)
      const slots = byDay.get(key) || []
      const item = el('li')
      item.append(el('strong', '', formatDay(key)), ': ')
      item.append(slots.length
        ? slots.map((s) => `${formatRange(s.start, s.end)} (${formatMinutes(s.minutes)})`).join(', ')
        : 'no free slots')
      items.push(item)
      day.setDate(day.getDate() + 1)
    }
    fillList($('free-slots'), items, 'No free slots this week.')
  }

  const describe = (record) =>
    `${record.title} (${record.category_label}, ${formatRange(record.start, record.end)})`

  const renderConflicts = (summary) => {
    const items = summary.conflicts.map(({ first, second }) => {
      const item = el('li')
      const icon = el('span', '', '⚠️ ')
      icon.setAttribute('aria-hidden', 'true')
      item.append(icon, el('span', 'warning', 'Conflict: '),
        `${formatDay(first.start)} — ${describe(first)} overlaps ${describe(second)}.`)
      return item
    })
    fillList($('conflicts'), items, 'No conflicts this week.')
  }

  const renderOverload = (summary) => {
    const items = summary.overloaded_days.map((day) => {
      const item = el('li')
      const icon = el('span', '', '⏳ ')
      icon.setAttribute('aria-hidden', 'true')
      item.append(icon, el('span', 'warning', 'Busy day: '),
        `${formatDay(day.date)} has ${formatMinutes(day.minutes)} scheduled, ` +
        `over your ${formatMinutes(day.limit_minutes)} limit. Consider adding a break.`)
      return item
    })
    fillList($('overload'), items, 'No overloaded days this week.')
  }

  const refreshSummary = async () => {
    try {
      const summary = await api('GET', `/api/summary?date=${toDateParam(calendar.getDate())}`)
      $('summary-range').textContent =
        `${formatDay(summary.week_start)} – ${formatDay(summary.week_end)}`
      renderFreeSlots(summary)
      renderConflicts(summary)
      renderOverload(summary)
    } catch (error) {
      $('summary-range').textContent = `Couldn't load this week's summary. ${error.message}`
    }
  }

  const refreshAll = () => {
    calendar.refetchEvents()
    refreshSummary()
  }

  // ---- Dialog -----------------------------------------------------------

  const showDeleteConfirm = (visible) => {
    deleteConfirm.hidden = !visible
    actions.hidden = visible
  }

  const openDialog = (record, returnFocusTo, start, end) => {
    editing = record
    opener = returnFocusTo || document.activeElement
    const readOnly = Boolean(record && record.read_only)

    $('event-dialog-title').textContent = !record ? 'Add event' : readOnly ? 'Event details' : 'Edit event'
    $('event-readonly-note').hidden = !readOnly
    $('event-readonly-note').textContent = record && record.source === 'google'
      ? 'This event is synced from Google Calendar. Change it in Google Calendar, then sync again in Settings.'
      : 'This event was imported from an .ics file, so it can\'t be changed here.'
    formError.textContent = ''
    showDeleteConfirm(false)

    if (record) {
      fields.title.value = record.title
      fields.category.value = record.category
      fields.start.value = record.start.slice(0, 16)
      fields.end.value = record.end.slice(0, 16)
      fields.notes.value = record.notes
    } else {
      form.reset()
      fields.start.value = toInputValue(start)
      fields.end.value = toInputValue(end)
    }

    Object.values(fields).forEach((field) => { field.disabled = readOnly })
    saveButton.hidden = readOnly
    deleteButton.hidden = !record || readOnly
    cancelButton.textContent = readOnly ? 'Close' : 'Cancel'

    dialog.showModal()
    ;(readOnly ? cancelButton : fields.title).focus()
  }

  const nextWholeHour = () => {
    const d = new Date()
    d.setMinutes(0, 0, 0)
    d.setHours(d.getHours() + 1)
    return d
  }

  $('add-event').addEventListener('click', (e) => {
    const start = nextWholeHour()
    openDialog(null, e.currentTarget, start, new Date(start.getTime() + 60 * 60 * 1000))
  })

  cancelButton.addEventListener('click', () => dialog.close())

  dialog.addEventListener('close', () => {
    if (opener && document.contains(opener)) opener.focus()
    else $('add-event').focus()
  })

  form.addEventListener('submit', async (e) => {
    e.preventDefault()
    if (fields.end.value <= fields.start.value) {
      formError.textContent = 'The end time must be after the start time.'
      fields.end.focus()
      return
    }
    const body = {
      title: fields.title.value,
      category: fields.category.value,
      start: fields.start.value,
      end: fields.end.value,
      notes: fields.notes.value,
    }
    saveButton.disabled = true
    try {
      if (editing) await api('PUT', `/api/events/${editing.id}`, body)
      else await api('POST', '/api/events', body)
      const message = editing ? `Saved changes to “${body.title}”.` : `Added “${body.title}”.`
      dialog.close()
      announce(message)
      refreshAll()
    } catch (error) {
      formError.textContent = error.message
    } finally {
      saveButton.disabled = false
    }
  })

  deleteButton.addEventListener('click', () => {
    $('delete-confirm-text').textContent =
      `Delete “${editing.title}” on ${formatDay(editing.start)} at ` +
      `${formatRange(editing.start, editing.end)}? This can't be undone.`
    showDeleteConfirm(true)
    $('delete-no').focus()
  })

  $('delete-no').addEventListener('click', () => {
    showDeleteConfirm(false)
    deleteButton.focus()
  })

  $('delete-yes').addEventListener('click', async () => {
    const title = editing.title
    try {
      await api('DELETE', `/api/events/${editing.id}`)
      opener = $('add-event') // the event's element is gone after deleting
      dialog.close()
      announce(`Deleted “${title}”.`)
      refreshAll()
    } catch (error) {
      formError.textContent = error.message
      showDeleteConfirm(false)
    }
  })

  // The assistant announces confirmed changes so the calendar and panel refresh.
  document.addEventListener('busybee:changed', refreshAll)

  calendar.render()
})
