import type { Sandbox } from '../api/api'

type Reach = Pick<Sandbox, 'network' | 'lan'>
export type NetworkChoice = 'all' | 'internet' | 'off'

export const NETWORKS: { value: NetworkChoice; label: string }[] = [
  { value: 'all', label: 'Internet and local network' },
  { value: 'internet', label: 'Internet only' },
  { value: 'off', label: 'Off' },
]
export const NETWORK_HINT = 'Internet only keeps its code away from this server, your router and other devices at home.'

export const networkOf = ({ network, lan }: Reach): NetworkChoice => !network ? 'off' : lan ? 'all' : 'internet'
export const networkLabel = (reach: Reach) => NETWORKS.find(({ value }) => value === networkOf(reach))!.label
export const reachOf = (choice: NetworkChoice): Reach => ({ network: choice !== 'off', lan: choice !== 'internet' })
