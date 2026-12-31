'use strict'

if (typeof globalThis.DOMException !== 'function') {
  throw new Error('opencode-voice requires native DOMException from Node 22.19 or newer')
}

module.exports = globalThis.DOMException
