import type { Asset } from '../resources/types'

export type PresenterMode = 'platform' | 'own' | 'none'

export interface PresenterProfile {
  id: number
  default_person_asset_id?: number | null
  display_name?: string
  role_title?: string
  consent_status?: string
  status?: string
}

export interface PresenterProfileResponse {
  profile: PresenterProfile | null
}

export interface PresenterSelection {
  mode: PresenterMode
  profileId: number | null
  personAssetId: number | null
  asset: Asset | null
}

export interface PresenterSelectionState {
  selection: PresenterSelection
  platformOptions: Asset[]
  ownOptions: Asset[]
  loading: boolean
  loadError: string
  saving: boolean
  saveError: string
  generationBlocked: boolean
  reload: () => Promise<void>
  chooseNone: () => void
  choosePerson: (asset: Asset) => Promise<boolean>
  retrySave: () => Promise<boolean>
}
