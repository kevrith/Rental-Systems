import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { AppNotices } from './AppNotices'

/** Just enough of `navigator.serviceWorker` to announce a new version. */
function fakeServiceWorker({ controlled }: { controlled: boolean }) {
  const update = vi.fn()
  const container = Object.assign(new EventTarget(), {
    controller: controlled ? {} : null,
    getRegistration: vi.fn().mockResolvedValue({ update }),
  })
  Object.defineProperty(navigator, 'serviceWorker', { value: container, configurable: true })
  return { container, update }
}

const takeControl = (container: EventTarget) =>
  act(() => {
    container.dispatchEvent(new Event('controllerchange'))
  })

const at = (hostname: string, pathname = '/', search = '') => ({ hostname, pathname, search })

afterEach(() => {
  Reflect.deleteProperty(navigator, 'serviceWorker')
})

describe('new version notice', () => {
  it('offers a reload when a newer version takes over an open page', () => {
    const { container } = fakeServiceWorker({ controlled: true })
    const reload = vi.fn()
    render(<AppNotices location={at('rent.kastra.co.ke')} reload={reload} />)
    expect(screen.queryByText(/new version/i)).toBeNull()

    takeControl(container)
    fireEvent.click(screen.getByRole('button', { name: 'Reload' }))

    expect(reload).toHaveBeenCalledOnce()
  })

  it('says nothing the first time the app is saved on a device', () => {
    const { container } = fakeServiceWorker({ controlled: false })
    render(<AppNotices location={at('rent.kastra.co.ke')} />)

    takeControl(container)

    expect(screen.queryByText(/new version/i)).toBeNull()
    // A later update on the same visit is still announced.
    takeControl(container)
    expect(screen.getByText(/new version/i)).toBeTruthy()
  })

  it('looks for a new version when the app is brought back to the front', async () => {
    const { update } = fakeServiceWorker({ controlled: true })
    render(<AppNotices location={at('rent.kastra.co.ke')} />)

    await act(async () => {
      document.dispatchEvent(new Event('visibilitychange'))
    })

    expect(update).toHaveBeenCalled()
  })

  it('works in a browser with no service workers', () => {
    render(<AppNotices location={at('rent.kastra.co.ke')} />)

    expect(screen.queryByText(/new version/i)).toBeNull()
  })
})

describe('backup address notice', () => {
  it('links to the same page on the main address', () => {
    render(<AppNotices location={at('rental-systems.vercel.app', '/accept-invite', '?token=abc')} />)

    const link = screen.getByRole('link', { name: 'Go to rent.kastra.co.ke' })
    expect(link.getAttribute('href')).toBe('https://rent.kastra.co.ke/accept-invite?token=abc')
  })

  it('can be closed, so the backup still works if the main address is down', () => {
    render(<AppNotices location={at('rental-systems.vercel.app')} />)

    fireEvent.click(screen.getByRole('button', { name: 'Stay here' }))

    expect(screen.queryByText(/backup address/i)).toBeNull()
  })

  it.each(['rent.kastra.co.ke', 'localhost'])('does not appear on %s', (hostname) => {
    render(<AppNotices location={at(hostname)} />)

    expect(screen.queryByText(/backup address/i)).toBeNull()
  })
})
