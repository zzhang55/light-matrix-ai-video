export type UserRole = 'merchant' | 'admin' | 'debugger'

export interface SessionUser {
  id: number
  account: string
  role: UserRole
  coin_balance?: number
  membership?: {
    plan_id?: string
    plan_name?: string
  }
}

export interface StoreInformationItem {
  id: string | number
  label: string
  value: string
  category: string
  source_text?: string
  confirmed?: boolean
  updated_at?: string
}

export interface StoreSummary {
  id: number
  name: string
  industry?: string
  city?: string
  script_brief?: string
  offer_brief?: string
  script_profile_saved?: boolean
  profile_incomplete?: boolean
  main_project?: string
  description?: string
  business_district?: string
  address?: string
  default_cta?: string
  store_features?: string[]
  professional_strengths?: string[]
  environment_strengths?: string[]
  target_customers?: string[]
  forbidden_claims?: string[]
  information_items?: StoreInformationItem[]
  default_platform?: 'douyin' | 'meituan'
  default_offer_id?: number | null
  default_content_mode?: 'auto' | 'boss_talk' | 'ai_micro_story'
}

export interface StoreProfile extends StoreSummary {
  store_features: string[]
  professional_strengths: string[]
  environment_strengths: string[]
  target_customers: string[]
  forbidden_claims: string[]
}

export interface StoreOfferComponent {
  id?: string
  component_id?: string
  name: string
  duration_minutes?: number | null
  duration_text?: string
  source_text?: string
  order?: number
}

export interface StoreOffer {
  id: number
  name: string
  source_text?: string
  components?: StoreOfferComponent[]
  components_confirmed?: boolean
  version?: number
  status?: 'active' | 'archived'
  price_text?: string
  booking_rule?: string
  restrictions?: string
  validity_text?: string
  confirmed_total_duration?: string
  platforms?: Array<'douyin' | 'meituan'>
  original_price?: string
  deal_price?: string
  service_items?: string[]
  service_duration?: string
  benefits?: string[]
  target_customers?: string[]
  selling_points?: string[]
  usage_limits?: string
  default_cta?: string
}

export interface StoreOfferDraft extends Omit<StoreOffer, 'id' | 'status' | 'version'> {
  id?: number
  status?: 'active' | 'archived'
  version?: number
  draft_text?: string
  needs_confirmation?: string[]
  requires_split_confirmation?: boolean
  warning?: string
  source?: string
}

export interface StoreOffersResponse {
  items: StoreOffer[]
}

export interface StoresResponse {
  items: StoreSummary[]
  active_store_id?: number | null
}

export interface StoreInformationOrganizeResponse {
  items: StoreInformationItem[]
  source_text?: string
  source?: string
  warning?: string
}

export interface BillingSummary {
  name?: string
  packages?: BillingItem[]
  memberships?: BillingItem[]
  costs?: Record<string, unknown>
}

export interface BillingItem {
  id: string
  name: string
  price: number
  points?: number
  monthly_points?: number
  store_limit?: number
  positioning?: string
  features?: string[]
  recommended?: boolean
}

export interface MeResponse {
  user: SessionUser
  store?: StoreProfile | null
  billing?: BillingSummary
}

export interface LoginResponse {
  token: string
  user: SessionUser
}
