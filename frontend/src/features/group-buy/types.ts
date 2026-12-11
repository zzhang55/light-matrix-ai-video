import type { MeResponse } from '../../api/types'

export type GroupBuyCreationMode = 'ai-cocreate'

export interface VoiceAsset {
  id: number
  store_id: number
  name: string
  purpose?: 'voice_style' | string
  mime_type?: string
  extension?: string
  size_bytes?: number
  fingerprint?: string
  consent_confirmed?: boolean
  consent_confirmed_at?: string
  storage_status?: 'ready' | 'processing' | 'failed' | string
  status?: 'active' | 'deleted' | string
  playback_url?: string
  created_at?: string
  updated_at?: string
  reused_existing?: boolean
}

export interface VoiceAssetsResponse { items: VoiceAsset[] }
export interface VoiceAssetPlaybackResponse { url: string; expires_in?: number }

export interface GroupBuyLaunchPayload {
  source: 'group-buy-workspace'
  storeId: number
  offerId: number
  offerVersion: number
  mode: GroupBuyCreationMode
  brief?: string
  voiceAssetId?: number | string
  personAssetId?: number
  roomAssetId?: number
}

export interface GroupBuyWorkspacePageProps {
  /**
   * App.tsx can pass its existing session state. When omitted, the page falls
   * back to loadMe(), which keeps the feature independently previewable.
   */
  me?: MeResponse
  onMeChange?: (me: MeResponse) => void
  onLaunch?: (payload: GroupBuyLaunchPayload) => void | Promise<void>
  storeSettingsUrl?: string
}
