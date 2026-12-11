import { useCallback, useEffect, useMemo, useState } from 'react'
import { api } from '../api/client'
import type { Asset } from '../features/resources/types'

type Boot={stores:any[];active_store_id?:number;assets:Asset[];runs:any[];generation_versions?:Record<string,string>}
type Inputs={object_name:string;object_description:string;person_asset_id:number|null;scene_asset_id:number|null;product_asset_id:number|null}
const goalLabels:Record<string,string>={ip_building:'打造 IP',project_ad:'项目广告',store_traffic:'到店引流'}
const activeDebugStatuses=new Set(['queued','generating'])

export function DebugPage(){
  const [boot,setBoot]=useState<Boot|null>(null)
  const [storeId,setStoreId]=useState<number>()
  const [run,setRun]=useState<any>(null)
  const [events,setEvents]=useState<any[]>([])
  const [goal,setGoal]=useState('project_ad')
  const [ideaIndex,setIdeaIndex]=useState(0)
  const [busy,setBusy]=useState('')
  const [loading,setLoading]=useState(true)
  const [error,setError]=useState('')
  const [inputs,setInputs]=useState<Inputs>({object_name:'',object_description:'',person_asset_id:null,scene_asset_id:null,product_asset_id:null})

  const load=useCallback(async(id?:number)=>{
    setLoading(true)
    setError('')
    try{
      const d=await api<Boot>(`/api/debug/bootstrap${id?`?store_id=${id}`:''}`)
      const activeId=d.active_store_id
      const activeStore=d.stores.find(s=>s.id===activeId)
      setBoot(d)
      setStoreId(activeId)
      setRun(null)
      setEvents([])
      setGoal('project_ad')
      setIdeaIndex(0)
      setInputs({
        object_name:activeStore?.main_project||'',
        object_description:'',
        person_asset_id:d.assets.find(a=>a.kind==='person')?.id||null,
        scene_asset_id:d.assets.find(a=>a.kind==='scene')?.id||null,
        product_asset_id:d.assets.find(a=>a.kind==='product')?.id||null,
      })
    }catch(e){
      setError(e instanceof Error?e.message:'调试数据加载失败')
    }finally{
      setLoading(false)
    }
  },[])

  useEffect(()=>{void load()},[load])

  function updateHistory(nextRun:any){
    setBoot(current=>current?{...current,runs:[nextRun,...current.runs.filter(item=>item.id!==nextRun.id)].slice(0,20)}:current)
  }

  async function requestRun(){
    const store=boot?.stores.find(s=>s.id===storeId)
    if(!store)throw new Error('请选择调试门店')
    return (await api<{run:any}>('/api/debug/runs',{method:'POST',body:JSON.stringify({store_id:store.id,...inputs,model_profile_id:'seedance-2.0',title:`${store.name} 白盒调试`})})).run
  }

  async function createRun(){
    setBusy('run')
    setError('')
    try{
      const nextRun=await requestRun()
      setRun(nextRun)
      updateHistory(nextRun)
      const detail=await api<{run:any;events:any[]}>(`/api/debug/runs/${nextRun.id}`)
      setRun(detail.run)
      setEvents(detail.events||[])
      updateHistory(detail.run)
      return detail.run
    }catch(e){
      setError(e instanceof Error?e.message:'创建失败')
      return null
    }finally{
      setBusy('')
    }
  }

  const activeShotOrders=useMemo(()=>new Set<number>((run?.shot_results||[]).filter((item:any)=>activeDebugStatuses.has(item.status)).map((item:any)=>Number(item.shot_order))),[run])

  async function action(name:string,body:any={}){
    const shotOrder=Number(body.shot_order||0)
    if(name==='shot'&&activeShotOrders.has(shotOrder)){
      setError(`镜头 ${shotOrder} 已在生成中，请等待当前任务完成`)
      return
    }
    setBusy(name==='shot'?`shot:${shotOrder}`:name)
    setError('')
    try{
      let current=run
      if(!current){
        current=await requestRun()
        setEvents([])
        updateHistory(current)
      }
      const result=await api<{run:any}>(`/api/debug/runs/${current.id}/${name}`,{method:'POST',body:JSON.stringify(body)})
      setRun(result.run)
      updateHistory(result.run)
      const detail=await api<{run:any;events:any[]}>(`/api/debug/runs/${current.id}`)
      setRun(detail.run)
      setEvents(detail.events||[])
      updateHistory(detail.run)
    }catch(e){
      setError(e instanceof Error?e.message:'调试操作失败')
    }finally{
      setBusy('')
    }
  }

  async function open(id:number){
    setBusy(`open:${id}`)
    setError('')
    try{
      const detail=await api<{run:any;events:any[]}>(`/api/debug/runs/${id}`)
      const nextRun=detail.run
      let context=boot
      if(!context||context.active_store_id!==nextRun.store_id){
        context=await api<Boot>(`/api/debug/bootstrap?store_id=${nextRun.store_id}`)
        setBoot(context)
      }
      const targetStore=context.stores.find(s=>s.id===nextRun.store_id)
      const validAsset=(kind:string,assetId:any)=>context!.assets.some(asset=>asset.kind===kind&&asset.id===Number(assetId))?Number(assetId):null
      setStoreId(context.active_store_id)
      setInputs({
        object_name:nextRun.object_name||targetStore?.main_project||'',
        object_description:nextRun.object_description||'',
        person_asset_id:validAsset('person',nextRun.person_asset_id),
        scene_asset_id:validAsset('scene',nextRun.scene_asset_id),
        product_asset_id:validAsset('product',nextRun.product_asset_id),
      })
      setRun(nextRun)
      setEvents(detail.events||[])
      setGoal(nextRun.selected_idea?.video_goal||'project_ad')
      setIdeaIndex(Number(nextRun.selected_idea?.idea_index||0))
      updateHistory(nextRun)
    }catch(e){
      setError(e instanceof Error?e.message:'打开失败')
    }finally{
      setBusy('')
    }
  }

  useEffect(()=>{
    if(!run?.id||activeShotOrders.size===0)return
    const id=Number(run.id)
    const timer=window.setInterval(async()=>{
      try{
        const detail=await api<{run:any;events:any[]}>(`/api/debug/runs/${id}`)
        setRun(detail.run)
        setEvents(detail.events||[])
        updateHistory(detail.run)
      }catch(e){
        setError(e instanceof Error?e.message:'调试结果刷新失败')
      }
    },5000)
    return()=>window.clearInterval(timer)
  },[activeShotOrders,run?.id])

  const ideaPack=run?.idea_outputs?.[goal]
  const ideas=ideaPack?.ideas_json?.ideas||[]
  const selected=ideas[ideaIndex]
  const seedance=run?.prompt_compilation?.['seedance-2.0']
  const payloads=run?.api_payloads||[]
  const groups=useMemo(()=>({person:boot?.assets.filter(a=>a.kind==='person')||[],scene:boot?.assets.filter(a=>a.kind==='scene')||[],product:boot?.assets.filter(a=>a.kind==='product')||[]}),[boot])

  if(!boot){
    if(loading)return <div className="migration-detail-skeleton"/>
    return <div className="migration-inline-error"><b>调试画布暂时无法加载</b><span>{error||'没有可用的调试数据'}</span><button className="btn btn-ghost" onClick={()=>void load()}>重新加载</button></div>
  }

  return <div className="debug-page">
    <section className="debug-toolbar card"><div><h3>白盒调试画布</h3><p className="muted">从创意、脚本、提示词到请求载荷逐层查看；真实单镜头提交需要再次确认。</p></div><div><button className="btn btn-ghost" onClick={()=>void createRun()} disabled={Boolean(busy)}>＋ 新建调试</button> <button className="btn btn-primary" onClick={()=>void action('ideas')} disabled={Boolean(busy)}>{busy==='ideas'?'生成中…':'生成三方向方案'}</button></div></section>
    {error&&<div className="migration-inline-error"><span>{error}</span><button className="btn btn-ghost" onClick={()=>setError('')}>关闭</button></div>}
    <div className="debug-history">{boot.runs.slice(0,8).map(item=><button className={`debug-run-chip${run?.id===item.id?' active':''}`} disabled={Boolean(busy)} key={item.id} onClick={()=>void open(item.id)}><b>#{item.id}</b><span>{item.title}</span></button>)}</div>
    <div className="debug-canvas migration-debug-canvas">
      <section className="debug-col"><Head n="1" title="输入素材"/><div className="field"><label>调试门店</label><select className="select" value={storeId} disabled={Boolean(busy)} onChange={e=>void load(Number(e.target.value))}>{boot.stores.map(item=><option key={item.id} value={item.id}>{item.name} · {item.industry}</option>)}</select></div>{(['person','scene','product'] as const).map(kind=><div className="field" key={kind}><label>{kind==='person'?'人物图':kind==='scene'?'场景图':'产品图'}</label><select className="select" value={inputs[`${kind}_asset_id`]||''} onChange={e=>setInputs({...inputs,[`${kind}_asset_id`]:Number(e.target.value)||null})}><option value="">不选择</option>{groups[kind].map(asset=><option key={asset.id} value={asset.id}>{asset.name}</option>)}</select></div>)}<div className="field"><label>广告对象</label><input className="input" value={inputs.object_name} onChange={e=>setInputs({...inputs,object_name:e.target.value})}/></div><div className="field"><label>补充要求</label><textarea className="textarea" value={inputs.object_description} placeholder="更像强广告，不要温柔科普" onChange={e=>setInputs({...inputs,object_description:e.target.value})}/></div><Json title="生成策略版本" value={boot.generation_versions}/>{run&&<Json title={`Debug Run #${run.id} 输入快照`} value={run.input_snapshot}/>} {events.length>0&&<Json title={`事件记录（${events.length}）`} value={events}/>}</section>
      <section className="debug-col"><Head n="2" title="三方向方案"/><div className="segmented">{Object.entries(goalLabels).map(([id,label])=><button key={id} className={goal===id?'active':''} onClick={()=>{setGoal(id);setIdeaIndex(0)}}>{label}</button>)}</div>{ideas.length?ideas.map((idea:any,index:number)=><button className={`debug-idea${index===ideaIndex?' active':''}`} key={index} onClick={()=>setIdeaIndex(index)}><span className="tag">{idea.duration_tier}s</span><h4>{idea.title}</h4><p>{idea.visual_hook||idea.first_hook}</p><small>{idea.creative_mechanism} · {idea.world_setting}</small></button>):<div className="empty compact-empty">还没有方案。点击上方“生成三方向方案”。</div>}<Json title="当前方案 JSON" value={ideaPack?.ideas_json}/></section>
      <section className="debug-col"><Head n="3" title="脚本拆解"/><button className="btn btn-primary btn-block" disabled={!selected||Boolean(busy)} onClick={()=>void action('script',{video_goal:goal,idea_index:ideaIndex})}>按选中方案生成脚本</button>{run?.script_json?.shots?.map((shot:any)=><article className="debug-shot" key={shot.order}><b>镜头 {shot.order} · {shot.duration}s</b><p>{shot.dialogue}</p><small>第一帧：{shot.opening_frame||'—'}</small><small>任务动作：{shot.task_action||shot.character_action||'—'}</small><small>场景作用：{shot.scene_role||'—'}</small><small>镜头：{shot.camera_plan||shot.shot_type||'—'}</small></article>)}<Json title="脚本 JSON" value={run?.script_json}/></section>
      <section className="debug-col"><Head n="4" title="提示词编译"/><button className="btn btn-ghost btn-block" disabled={!run?.script_json||Boolean(busy)} onClick={()=>void action('compile')}>重新编译 Prompt</button>{seedance&&<div className={`notice${seedance.validation?.warnings?.length?' warn':''}`}>Seedance 编译状态：{seedance.validation?.status||'ok'} · {seedance.validation?.warnings?.length||0} 个提醒</div>}{seedance?.requests?.map((request:any)=><Text key={request.shot_order} title={`Seedance 镜头 ${request.shot_order} Prompt`} value={request.input?.prompt}/>) }<Json title="Seedance 编译 JSON" value={seedance}/></section>
      <section className="debug-col"><Head n="5" title="API 请求"/><button className="btn btn-ghost btn-block" disabled={!seedance||Boolean(busy)} onClick={()=>void action('payload')}>刷新 Payload</button>{payloads.map((payload:any)=><Json key={payload.shot_order} title={`镜头 ${payload.shot_order} Payload`} value={payload.payload}/>)}</section>
      <section className="debug-col"><Head n="6" title="视频结果"/>{payloads.map((payload:any)=>{const active=activeShotOrders.has(Number(payload.shot_order));return <button className="btn btn-primary btn-block" key={payload.shot_order} disabled={Boolean(busy)||active} onClick={()=>{if(confirm('确认向 Seedance 提交这个调试镜头？调试账号不扣商家点数，但会调用真实供应商。'))void action('shot',{shot_order:payload.shot_order})}}>{active?'生成中…':busy===`shot:${payload.shot_order}`?'提交中…':`生成镜头 ${payload.shot_order}`}</button>})}{run?.shot_results?.map((result:any)=><article className="debug-shot" key={result.id}><b>镜头 {result.shot_order} · {result.status}</b>{result.result_url&&<video controls src={result.result_url}/>}<p>{result.error||result.provider_task_id||'等待供应商任务号'}</p><small>{result.note||''}</small></article>)}</section>
    </div>
  </div>
}

function Head({n,title}:{n:string;title:string}){return <div className="debug-col-head"><span>{n}</span><b>{title}</b></div>}
function Json({title,value}:{title:string;value:any}){return <details className="prompt-details compact"><summary>{title}</summary><pre>{JSON.stringify(value||{},null,2)}</pre></details>}
function Text({title,value}:{title:string;value?:string}){return <details className="prompt-details compact"><summary>{title}</summary><pre>{value||''}</pre></details>}
