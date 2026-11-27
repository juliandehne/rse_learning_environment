// Assistant box: send a request, show the reply, and ask the user to confirm
// any proposed change. Nothing is saved unless the user clicks Confirm.
document.addEventListener('DOMContentLoaded', () => {
  'use strict'

  const $ = (id) => document.getElementById(id)
  const form = $('assistant-form')
  const input = $('assistant-message')
  const askButton = $('assistant-ask')
  const reply = $('assistant-reply')
  const dialog = $('assistant-dialog')
  const confirmButton = $('assistant-confirm')
  const cancelButton = $('assistant-cancel')

  let pending = null // proposal awaiting the user's decision

  const TITLES = {
    create: 'Add this event?',
    move: 'Move this event?',
    delete: 'Delete this event?',
  }

  const show = (text, isError = false) => {
    reply.textContent = text
    reply.classList.toggle('is-error', isError)
  }

  const post = async (url, body) => {
    const options = { method: 'POST', headers: { Accept: 'application/json' } }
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

  const openConfirm = (proposal) => {
    pending = proposal
    const isDelete = proposal.action === 'delete'
    $('assistant-dialog-title').textContent = TITLES[proposal.action]
    $('assistant-change').textContent = proposal.description
    $('assistant-reason').textContent = proposal.reason ? `Why: ${proposal.reason}` : ''
    confirmButton.textContent = isDelete ? 'Yes, delete' : 'Confirm'
    confirmButton.className = isDelete ? 'button-danger' : 'button-primary'
    dialog.showModal()
    // Deleting can't be undone, so start on the safe choice.
    ;(isDelete ? cancelButton : confirmButton).focus()
  }

  form.addEventListener('submit', async (e) => {
    e.preventDefault()
    const message = input.value.trim()
    if (!message) {
      show('Please type a request first.', true)
      input.focus()
      return
    }
    askButton.disabled = true
    show('Thinking…')
    try {
      const data = await post('/assistant/ask', { message })
      show(data.reply || (data.proposal ? 'Here is a suggestion.' : ''))
      if (data.proposal) openConfirm(data.proposal)
    } catch (error) {
      show(error.message, true)
    } finally {
      askButton.disabled = false
    }
  })

  confirmButton.addEventListener('click', async () => {
    const proposal = pending
    if (!proposal) return
    pending = null // settled: closing the dialog must not cancel it as well
    confirmButton.disabled = true
    try {
      const data = await post(`/assistant/confirm/${encodeURIComponent(proposal.id)}`)
      show(data.message)
      document.dispatchEvent(new CustomEvent('busybee:changed'))
    } catch (error) {
      show(error.message, true)
    } finally {
      confirmButton.disabled = false
      dialog.close()
    }
  })

  cancelButton.addEventListener('click', () => dialog.close())

  // Closing by Cancel, Escape or anything else discards the proposal.
  dialog.addEventListener('close', () => {
    if (pending) {
      const proposal = pending
      pending = null
      post(`/assistant/cancel/${encodeURIComponent(proposal.id)}`).catch(() => {})
      show('Cancelled. Nothing was changed.')
    }
    input.focus()
  })
})
