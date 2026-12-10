/**
 * Browser-side WebAuthn helpers (Sprint 25, US-108).
 *
 * The server hands back options with base64url-encoded byte fields (challenge,
 * user id, credential ids); `navigator.credentials.create/get` need real
 * `ArrayBuffer`s for those same fields. Modern browsers' `PublicKeyCredential`
 * also exposes `toJSON()`, which already produces exactly the shape the
 * server's `webauthn` library expects back — but it isn't universal yet, so a
 * manual fallback covers browsers without it.
 */

export const PASSKEY_UNSUPPORTED =
  'This browser cannot use passkeys. Open RentFlow on its main address in an up-to-date browser.'

const PASSKEY_WRONG_ADDRESS =
  'Passkeys do not work on this web address. Open RentFlow on its main address and try again.'

const PASSKEY_ALREADY_HERE =
  'This device or password manager already has a passkey for your account. Choose a different one, such as your phone or a security key.'

const PASSKEY_PROMPT_CLOSED =
  'The passkey prompt was cancelled or timed out. Try again, and choose your phone if this device has no passkey.'

/**
 * A plain message for the browser failures whose own text helps nobody. A
 * passkey belongs to one domain, and on any other the browser refuses with
 * `SecurityError`; registering where the account already has one fails with
 * `InvalidStateError`; closing the prompt is `NotAllowedError`. Anything else
 * is left to the caller, so a real server message is never hidden.
 */
export function passkeyErrorMessage(error: unknown): string | null {
  switch ((error as { name?: string } | null | undefined)?.name) {
    case 'SecurityError':
      return PASSKEY_WRONG_ADDRESS
    case 'InvalidStateError':
      return PASSKEY_ALREADY_HERE
    case 'NotAllowedError':
      return PASSKEY_PROMPT_CLOSED
    default:
      return null
  }
}

export function isWebauthnSupported(): boolean {
  return typeof window !== 'undefined' && 'PublicKeyCredential' in window
}

function base64urlToBuffer(base64url: string): ArrayBuffer {
  const padded = base64url.replace(/-/g, '+').replace(/_/g, '/').padEnd(
    base64url.length + ((4 - (base64url.length % 4)) % 4),
    '=',
  )
  const binary = atob(padded)
  const bytes = new Uint8Array(binary.length)
  for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i)
  return bytes.buffer
}

function bufferToBase64url(buffer: ArrayBuffer): string {
  const bytes = new Uint8Array(buffer)
  let binary = ''
  for (const byte of bytes) binary += String.fromCharCode(byte)
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
function credentialToJson(credential: PublicKeyCredential): any {
  const withToJson = credential as unknown as { toJSON?: () => unknown }
  if (typeof withToJson.toJSON === 'function') return withToJson.toJSON()

  const response = credential.response as AuthenticatorAttestationResponse &
    AuthenticatorAssertionResponse
  const base: Record<string, unknown> = {
    id: credential.id,
    rawId: bufferToBase64url(credential.rawId),
    type: credential.type,
    clientExtensionResults: credential.getClientExtensionResults(),
  }
  if (response.attestationObject) {
    base.response = {
      clientDataJSON: bufferToBase64url(response.clientDataJSON),
      attestationObject: bufferToBase64url(response.attestationObject),
    }
  } else {
    base.response = {
      clientDataJSON: bufferToBase64url(response.clientDataJSON),
      authenticatorData: bufferToBase64url(response.authenticatorData),
      signature: bufferToBase64url(response.signature),
      userHandle: response.userHandle ? bufferToBase64url(response.userHandle) : null,
    }
  }
  return base
}

export async function createPasskey(optionsJson: string): Promise<unknown> {
  const options = JSON.parse(optionsJson)
  const publicKey: CredentialCreationOptions['publicKey'] = {
    ...options,
    challenge: base64urlToBuffer(options.challenge),
    user: { ...options.user, id: base64urlToBuffer(options.user.id) },
    excludeCredentials: (options.excludeCredentials ?? []).map((cred: { id: string; type: string }) => ({
      ...cred,
      id: base64urlToBuffer(cred.id),
    })),
  }
  const credential = await navigator.credentials.create({ publicKey })
  if (!credential) throw new Error('No passkey was created')
  return credentialToJson(credential as PublicKeyCredential)
}

export async function getPasskeyAssertion(optionsJson: string): Promise<unknown> {
  const options = JSON.parse(optionsJson)
  const publicKey: CredentialRequestOptions['publicKey'] = {
    ...options,
    challenge: base64urlToBuffer(options.challenge),
    allowCredentials: (options.allowCredentials ?? []).map((cred: { id: string; type: string }) => ({
      ...cred,
      id: base64urlToBuffer(cred.id),
    })),
  }
  const credential = await navigator.credentials.get({ publicKey })
  if (!credential) throw new Error('No passkey was selected')
  return credentialToJson(credential as PublicKeyCredential)
}
