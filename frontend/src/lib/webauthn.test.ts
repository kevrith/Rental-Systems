import { describe, expect, it } from 'vitest'

import { passkeyErrorMessage } from './webauthn'

const named = (name: string) => Object.assign(new Error('browser text'), { name })

describe('passkeyErrorMessage', () => {
  it('explains a passkey that belongs to another web address', () => {
    expect(passkeyErrorMessage(named('SecurityError'))).toMatch(/do not work on this web address/i)
  })

  it('says to pick a different device when this one already holds the passkey', () => {
    const message = passkeyErrorMessage(named('InvalidStateError'))

    expect(message).toMatch(/already has a passkey/i)
    expect(message).toMatch(/different one/i)
  })

  it('treats a closed prompt as something to try again, not a failure of the account', () => {
    expect(passkeyErrorMessage(named('NotAllowedError'))).toMatch(/cancelled or timed out/i)
  })

  it('leaves every other failure to the caller', () => {
    expect(passkeyErrorMessage(new Error('boom'))).toBeNull()
    expect(passkeyErrorMessage(undefined)).toBeNull()
  })
})
