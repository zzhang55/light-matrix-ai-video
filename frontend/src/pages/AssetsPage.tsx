import { FormEvent, useCallback, useEffect, useId, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, loadMe } from '../api/client'
import { safeCreationReturnTo } from '../features/creation/navigation'
import { VoiceAssetPicker } from '../features/group-buy'
import type { Asset, AssetKind, AssetsResponse, Verification, VerificationsResponse } from '../features/resources/types'

type ResourceKind = AssetKind | 'voice'

const kinds: Record<AssetKind, { tab:string; label:string; empty:string }> = {
  person:{tab:'人物素材',label:'人物',empty:'上传人物照片，之后可以提交真人认证'},
  scene:{tab:'场景素材',label:'场景',empty:'上传门店前台、包间或其他真实场景'},
  product:{tab:'产品素材',label:'产品 / 仪器',empty:'上传项目产品、仪器或包装图片'},
}

const resourceKinds: ResourceKind[] = ['person', 'scene', 'product', 'voice']

const sceneRoles = [
  { value:'storefront', label:'门头 / 入口' },
  { value:'front_desk', label:'前台 / 大厅' },
  { value:'lounge', label:'休息区' },
  { value:'service_room', label:'项目房 / 包间' },
  { value:'service_process', label:'服务过程' },
  { value:'equipment', label:'设备 / 仪器' },
  { value:'product', label:'产品细节' },
  { value:'other', label:'其他场景' },
]

const dialogFocusableSelector = [
  'a[href]',
  'button:not(:disabled)',
  'input:not(:disabled)',
  'select:not(:disabled)',
  'textarea:not(:disabled)',
  '[tabindex]:not([tabindex="-1"])',
].join(',')

async function fileData(file: File) {
  return await new Promise<string>((resolve, reject) => { const reader=new FileReader(); reader.onload=()=>resolve(String(reader.result)); reader.onerror=()=>reject(new Error('图片读取失败')); reader.readAsDataURL(file) })
}

export function AssetsPage() {
  const navigate=useNavigate()
  const uploadDialogTitleId=useId()
  const verificationDialogTitleId=useId()
  const uploadDialogRef=useRef<HTMLFormElement>(null)
  const verificationDialogRef=useRef<HTMLDivElement>(null)
  const dialogReturnFocusRef=useRef<HTMLElement|null>(null)
  const [pageContext]=useState(()=>{
    const params=new URLSearchParams(window.location.search)
    const requestedKind=params.get('kind')
    const requestedReturn=params.get('returnTo')
    const requestedStoreId=Number(params.get('storeId')||params.get('store_id')||0)
    return {
      kind:(requestedKind==='person'||requestedKind==='product'||requestedKind==='scene'||requestedKind==='voice'?requestedKind:'scene') as ResourceKind,
      returnTo:safeCreationReturnTo(requestedReturn, '/store'),
      storeId:Number.isInteger(requestedStoreId)&&requestedStoreId>0?requestedStoreId:null,
    }
  })
  const [kind,setKind]=useState<ResourceKind>(pageContext.kind), [assets,setAssets]=useState<Asset[]>([]), [verifications,setVerifications]=useState<Verification[]>([])
  const [activeStoreId,setActiveStoreId]=useState<number|null>(null)
  const [loading,setLoading]=useState(true), [error,setError]=useState(''), [notice,setNotice]=useState(''), [uploading,setUploading]=useState(false), [showUpload,setShowUpload]=useState(false)
  const [verifyAsset,setVerifyAsset]=useState<Asset|null>(null), [submitting,setSubmitting]=useState(false)
  const load=useCallback(async()=>{setError('');try{const storeQuery=pageContext.storeId?`?store_id=${encodeURIComponent(pageContext.storeId)}`:'';const [a,v,me]=await Promise.all([api<AssetsResponse>(`/api/assets${storeQuery}`),api<VerificationsResponse>(`/api/portrait-verifications${storeQuery}`),loadMe()]);setAssets(a.items||[]);setVerifications(v.items||[]);setActiveStoreId(pageContext.storeId||me.store?.id||null)}catch(e){setError(e instanceof Error?e.message:'素材加载失败')}finally{setLoading(false)}},[pageContext.storeId])
  useEffect(()=>{void load()},[load])
  const items=useMemo(()=>kind==='voice'?[]:assets.filter(a=>a.kind===kind),[assets,kind])
  const verification=(assetId:number)=>verifications.find(v=>v.person_asset_id===assetId)

  function rememberDialogTrigger(target:HTMLElement){dialogReturnFocusRef.current=target}
  function restoreDialogFocus(){
    const target=dialogReturnFocusRef.current
    dialogReturnFocusRef.current=null
    window.requestAnimationFrame(()=>{
      if(target?.isConnected){target.focus();return}
      document.querySelector<HTMLElement>('[data-assets-upload-trigger]')?.focus()
    })
  }
  function openUpload(target:HTMLElement){rememberDialogTrigger(target);setShowUpload(true)}
  function closeUpload(){setShowUpload(false);restoreDialogFocus()}
  function openVerification(asset:Asset,target:HTMLElement){rememberDialogTrigger(target);setVerifyAsset(asset)}
  function closeVerification(){setVerifyAsset(null);restoreDialogFocus()}

  async function upload(event:FormEvent<HTMLFormElement>){
    event.preventDefault()
    if(kind==='voice')return
    setUploading(true)
    setError('')
    const form=new FormData(event.currentTarget),file=form.get('image')
    try{
      if(!(file instanceof File)||!file.size)throw new Error('请选择图片')
      await api<Asset>(`/api/assets/${kind}`,{
        method:'POST',
        body:JSON.stringify({
          store_id:pageContext.storeId||undefined,
          name:String(form.get('name')||''),
          description:String(form.get('description')||''),
          scene_role:kind==='scene'?String(form.get('scene_role')||'other'):undefined,
          consent_checked:form.get('consent')==='on',
          image_data:await fileData(file),
        }),
      })
      closeUpload()
      setNotice(kind==='person'?'人物已上传，可以继续提交真人认证':'素材已上传')
      await load()
    }catch(e){
      setError(e instanceof Error?e.message:'上传失败')
    }finally{
      setUploading(false)
    }
  }
  async function rename(asset:Asset){const value=window.prompt('请输入新的素材名称',asset.name)?.trim();if(!value)return;try{await api(`/api/assets/${asset.id}`,{method:'PUT',body:JSON.stringify({name:value})});await load()}catch(e){setError(e instanceof Error?e.message:'改名失败')}}
  async function updateSceneRole(asset:Asset,sceneRole:string){if(asset.kind!=='scene'||asset.scene_role===sceneRole)return;setError('');try{await api(`/api/assets/${asset.id}`,{method:'PUT',body:JSON.stringify({scene_role:sceneRole})});setNotice('场景类型已更新');await load()}catch(e){setError(e instanceof Error?e.message:'场景类型更新失败')}}
  async function remove(asset:Asset){if(!window.confirm(`确定删除“${asset.name}”吗？`))return;try{await api(`/api/assets/${asset.id}`,{method:'DELETE'});setNotice('素材已删除');await load()}catch(e){setError(e instanceof Error?e.message:'删除失败')}}
  async function requestVerification(event:FormEvent<HTMLFormElement>){event.preventDefault();if(!verifyAsset)return;setSubmitting(true);const form=new FormData(event.currentTarget);try{await api('/api/portrait-verifications',{method:'POST',body:JSON.stringify({store_id:pageContext.storeId||undefined,person_asset_id:verifyAsset.id,subject_name:String(form.get('subject_name')||''),merchant_note:String(form.get('merchant_note')||''),consent_confirmed:form.get('consent')==='on'})});setNotice('认证申请已提交，等待平台准备二维码');await load()}catch(e){setError(e instanceof Error?e.message:'提交失败')}finally{setSubmitting(false)}}
  const activeVerification=verifyAsset?verification(verifyAsset.id):undefined
  const canSubmitVerification=!activeVerification||activeVerification.status==='rejected'
  useEffect(()=>{
    const dialog=showUpload?uploadDialogRef.current:verifyAsset?verificationDialogRef.current:null
    if(!dialog)return
    const activeDialog=dialog
    const frame=window.requestAnimationFrame(()=>{
      const initial=activeDialog.querySelector<HTMLElement>('[data-dialog-initial-focus]')
        || activeDialog.querySelector<HTMLElement>(dialogFocusableSelector)
        || activeDialog
      initial.focus()
    })
    function onKeyDown(event:KeyboardEvent){
      if(event.key==='Escape'){
        event.preventDefault()
        if(showUpload)closeUpload()
        else closeVerification()
        return
      }
      if(event.key!=='Tab')return
      const focusable=Array.from(activeDialog.querySelectorAll<HTMLElement>(dialogFocusableSelector))
      if(!focusable.length){event.preventDefault();activeDialog.focus();return}
      const first=focusable[0],last=focusable[focusable.length-1]
      const active=document.activeElement
      if(event.shiftKey&&(active===first||!activeDialog.contains(active))){event.preventDefault();last.focus()}
      else if(!event.shiftKey&&(active===last||!activeDialog.contains(active))){event.preventDefault();first.focus()}
    }
    document.addEventListener('keydown',onKeyDown)
    return()=>{window.cancelAnimationFrame(frame);document.removeEventListener('keydown',onKeyDown)}
  },[showUpload,verifyAsset?.id])
  useEffect(()=>{
    if(!verifyAsset||!activeVerification||!['pending','qr_ready','submitted'].includes(activeVerification.status))return
    const timer=window.setInterval(()=>{void load()},4_000)
    return()=>window.clearInterval(timer)
  },[verifyAsset?.id,activeVerification?.status,load])

  return <>
    <div className="section-head migration-page-head"><div><h3>门店素材管理</h3><p>图片与参考声音都按当前门店保存，确认后可在团购引流和现有创作流程中复用。</p></div><div className="form-actions"><button className="btn btn-ghost" onClick={()=>navigate(pageContext.returnTo)}>← 返回</button>{kind!=='voice'&&<button className="btn btn-primary" data-assets-upload-trigger onClick={event=>openUpload(event.currentTarget)}>＋ 上传{kinds[kind].label}</button>}</div></div>
    {notice&&<div className="notice">{notice}</div>}{error&&<div className="migration-inline-error"><span>{error}</span><button className="btn btn-ghost" onClick={()=>void load()}>重试</button></div>}
    <div className="asset-tabs">{resourceKinds.map(key=><button key={key} className={kind===key?'active':''} onClick={()=>setKind(key)}>{key==='voice'?'声音素材':kinds[key].tab}{key==='voice'?'':` · ${assets.filter(a=>a.kind===key).length}`}</button>)}</div>
    {kind==='voice'?<VoiceAssetPicker storeId={activeStoreId} mode="manage"/>:<>
    {kind==='scene'&&<div className="notice">原图会永久保留。团购视频直接使用原始门店照片，只做轻微推镜、光影和字幕处理，不会让 AI 重画门店布局。</div>}
    {kind==='person'&&<div className="notice">平台预置人物可直接使用；商家本人照片需要提交真人认证，扫码授权完成后才能用于生成。</div>}
    {loading?<div className="migration-detail-skeleton"/>:items.length?<div className="asset-grid">{items.map(asset=>{
      const v=verification(asset.id)
      const ready=asset.delivery?.ready!==false
      const statusText=asset.is_platform_asset
        ? '平台预置，可直接使用'
        : asset.kind==='person'
          ? v?.status==='completed'?'认证完成，可使用':v?'认证处理中':'待真人认证'
          : ready?'可用于视频生成':asset.delivery?.message||'暂不可用'
      return <article className={`asset-card${ready?'':' asset-unavailable'}`} key={asset.id}>
        <div className="asset-image">
          <img src={asset.url} alt={asset.name}/>
          <span className="asset-kind">{asset.is_platform_asset?'平台人物':kinds[asset.kind].label}</span>
        </div>
        <div className="asset-info">
          <div className="asset-card__heading">
            <div className="asset-card__summary">
              <h4>{asset.name}</h4>
              <small className="asset-card__status">{statusText}</small>
            </div>
            {!asset.is_platform_asset&&<div className="asset-actions">
              {asset.kind==='person'&&<button className="btn btn-ghost" onClick={event=>openVerification(asset,event.currentTarget)}>真人认证</button>}
              <button className="icon-btn" type="button" title="改名" aria-label={`修改“${asset.name}”的名称`} onClick={()=>void rename(asset)}>✎</button>
              <button className="icon-btn" type="button" title="删除" aria-label={`删除“${asset.name}”`} onClick={()=>void remove(asset)}>×</button>
            </div>}
          </div>
          {asset.kind==='scene'&&!asset.is_platform_asset&&<label className="asset-role-field">
            <span>场景用途</span>
            <select className="input asset-role-select" value={asset.scene_role||'other'} onChange={event=>void updateSceneRole(asset,event.target.value)}>
              {sceneRoles.map(role=><option key={role.value} value={role.value}>{role.label}</option>)}
            </select>
          </label>}
        </div>
      </article>
    })}</div>:<div className="upload-zone"><div className="big">＋</div><h3>还没有{kinds[kind].label}素材</h3><p>{kinds[kind].empty}</p><button className="btn btn-lime" data-assets-upload-trigger onClick={event=>openUpload(event.currentTarget)}>选择图片</button></div>}
    </>}
    {showUpload&&kind!=='voice'&&<div className="migration-modal-backdrop" role="presentation" onMouseDown={e=>{if(e.target===e.currentTarget)closeUpload()}}>
      <form ref={uploadDialogRef} className="modal" role="dialog" aria-modal="true" aria-labelledby={uploadDialogTitleId} tabIndex={-1} onSubmit={upload}>
        <div className="modal-head"><h3 id={uploadDialogTitleId}>上传{kinds[kind].label}素材</h3><button type="button" className="icon-btn" aria-label="关闭上传素材弹层" onClick={closeUpload}>×</button></div>
        <div className="field"><label>素材名称</label><input className="input" name="name" data-dialog-initial-focus placeholder={kind==='person'?'例如：店长本人':kind==='scene'?'例如：门店前台':'例如：补水仪器'}/></div>
        {kind==='scene'&&<div className="field">
          <label>这是门店哪里</label>
          <select className="input" name="scene_role" defaultValue="front_desk" required>
            {sceneRoles.map(role=><option key={role.value} value={role.value}>{role.label}</option>)}
          </select>
        </div>}
        <div className="field"><label>选择图片</label><input className="input" type="file" name="image" accept="image/jpeg,image/png,image/webp" required/></div>
        {kind==='person'
          ? <label className="consent-line"><input type="checkbox" name="consent" required/> 我确认已获得该人物素材的合法使用授权。</label>
          : <div className="field"><label>素材说明（选填）</label><textarea className="textarea" name="description"/></div>}
        <div className="form-actions"><button type="button" className="btn btn-ghost" onClick={closeUpload}>取消</button><button className="btn btn-primary" disabled={uploading}>{uploading?'上传中…':'确认上传'}</button></div>
      </form>
    </div>}
    {verifyAsset&&<div className="migration-modal-backdrop" role="presentation" onMouseDown={e=>{if(e.target===e.currentTarget)closeVerification()}}><div ref={verificationDialogRef} className="modal portrait-modal" role="dialog" aria-modal="true" aria-labelledby={verificationDialogTitleId} tabIndex={-1}><div className="modal-head"><div><h3 id={verificationDialogTitleId}>{activeVerification?.status==='rejected'?'重新提交真人认证':'真人认证'}</h3><p className="muted">{verifyAsset.name}</p></div><button type="button" className="icon-btn" aria-label="关闭真人认证弹层" onClick={closeVerification}>×</button></div>{!canSubmitVerification&&activeVerification?<><div className="notice"><b>当前状态：{activeVerification.status==='pending'?'等待平台准备二维码':activeVerification.status==='qr_ready'?'请由本人扫码认证':activeVerification.status==='submitted'?'平台处理中':activeVerification.status==='completed'?'认证完成':'需要重新提交'}</b>{activeVerification.operator_note&&<><br/>{activeVerification.operator_note}</>}</div>{activeVerification.qr_image_url&&<img className="portrait-qr" src={activeVerification.qr_image_url} alt="真人认证二维码"/>}{activeVerification.verification_url&&<a className="btn btn-outline btn-block migration-button-link" href={activeVerification.verification_url} target="_blank" rel="noreferrer">打开认证页面 ↗</a>}</>:<form onSubmit={requestVerification}>{activeVerification?.status==='rejected'&&<div className="notice warn"><b>上次申请需要重新提交</b><br/>{activeVerification.operator_note||'请检查人物照片和授权信息后重新申请。'}</div>}<div className="field"><label>出镜人称呼</label><input className="input" name="subject_name" data-dialog-initial-focus defaultValue={verifyAsset.name} required/></div><div className="field"><label>给平台的备注（选填）</label><textarea className="textarea" name="merchant_note"/></div><label className="consent-line"><input type="checkbox" name="consent" required/> 我确认将由出镜本人扫码，并已取得其授权。</label><div className="form-actions"><button type="button" className="btn btn-ghost" onClick={closeVerification}>取消</button><button className="btn btn-primary" disabled={submitting}>{submitting?'提交中…':activeVerification?.status==='rejected'?'重新提交申请':'提交申请'}</button></div></form>}</div></div>}
  </>
}
