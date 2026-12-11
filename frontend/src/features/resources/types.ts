import type { StoreSummary } from '../../api/types'

export interface StoresResponse { items: StoreSummary[]; active_store_id?: number }
export interface Order { id:number; order_no:string; type:string; item_name:string; amount:number; points:number; status:string; created_at?:string }
export interface Transaction { id:number; amount:number; reason:string; related_type?:string; created_at?:string }
export interface Idea {
  title:string
  duration_tier?:number
  visual_hook?:string
  first_hook?:string
  target_audience?:string
  core_selling_point?:string
  suggested_structure?:string
  creative_mechanism?:string
  world_setting?:string
  product_role?:string
  required_assets?:string[]
}
export interface IdeaRecord {
  id:number
  video_goal?:string
  ad_kind?:string
  presenter_mode?:string
  presenter_preference?:'auto'|'platform'|'own'|'none'
  object_name?:string
  object_description?:string
  person_asset_id?:number
  scene_asset_id?:number
  product_asset_id?:number
  created_at?:string
  ideas_json?:{ideas?:Idea[]}
  billing_status?:string
  free_refresh_used?:boolean
  initial_batch_granted?:boolean
  coin_cost?:number
  source?:string
  selected_idea_index?:number
  planner_result_type?:string
  planner_warning?:string
  planner_failure_category?:string
  creation_mode?:'standard'|'creative'
  target_duration?:number
  creative_module_ids?:string[]
  module_ids?:string[]
  creative_chat_id?:number|string
  creative_chat_version_id?:number
  creative_card?:Record<string,unknown>
}

export interface CreativeChatMessage {
  id?:number|string
  role:'user'|'assistant'|'system'
  content:string
  created_at?:string
}

export interface CreativeChatVersion {
  id:number
  creative_card:Record<string,unknown>
  source?:string
  status?:'applied'|'pending'|'saved'|string
  based_on_message_id?:number|string
  created_at?:string
  applied_at?:string
}

export interface CreativeChat {
  id:number|string
  phase?:string
  messages:CreativeChatMessage[]
  creative_card?:Record<string,unknown>
  creative_module_ids?:string[]
  object_name?:string
  object_description?:string
  locked_facts?:Record<string,unknown>
  applied_version_id?:number
  pending_version_id?:number|null
  pending_card?:Record<string,unknown>|null
  versions:CreativeChatVersion[]
}

export type AssetKind = 'person' | 'scene' | 'product'
export interface AssetDelivery { ready?:boolean; method?:string; message?:string }
export interface Asset {
  id:number
  store_id?:number
  kind:AssetKind
  name:string
  url:string
  description?:string
  scene_role?:string
  consent_checked?:boolean
  is_platform_asset?:boolean
  platform_key?:string
  asset_origin?:string
  verification_request_id?:number|null
  verified_bound_at?:string|null
  presenter_usable?:boolean
  presenter_mode?:'platform'|'own'|null
  presenter_unavailable_reason?:string
  created_at?:string
  focal_point?:string|{x?:number;y?:number}
  object_position?:string
  delivery?:AssetDelivery
  status?:string
}
export interface Verification { id:number; person_asset_id:number; subject_name?:string; status:string; qr_image_url?:string; verification_url?:string; operator_note?:string; merchant_note?:string; volcengine_asset_id?:string }
export interface AssetsResponse { items:Asset[] }
export interface VerificationsResponse { items:Verification[] }
