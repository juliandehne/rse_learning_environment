// Move focus to the import result after the page reloads, so screen readers
// announce it and keyboard users start from there.
document.addEventListener('DOMContentLoaded', () => {
  const message = document.querySelector('[data-flash]')
  if (message) message.focus()
})
