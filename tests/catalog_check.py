#!/usr/bin/env python3
"""Guarded Omarchy catalog uses actual provider code without executing commands."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(prefix='keystroke-catalog-') as temp:
    work=Path(temp)
    for folder in ['providers','core','omarchy']:
        shutil.copytree(root/folder,work/folder)
    (work/'qs').symlink_to('/usr/share/omarchy/shell')
    (work/'shell.qml').write_text('''import QtQuick
import Quickshell
import "providers"
ShellRoot {
  OmarchyMenu { id: menu }
  function check(ok,msg) { if(!ok) { console.log("FAIL",msg); Qt.quit(); throw Error(msg) } }
  Timer { interval:100; running:true; onTriggered: {
    menu.items = {
      root:{id:"root",parent:"",kind:"menu",label:"Root",aliases:[]},
      group:{id:"group",parent:"root",kind:"menu",label:"Group",aliases:[],when:"guard-parent"},
      child:{id:"child",parent:"group",kind:"action",label:"Child",aliases:[],action:"never-run"},
      guarded:{id:"guarded",parent:"root",kind:"action",label:"Guarded",aliases:[],when:"guard-child",action:"never-run"},
      visible:{id:"visible",parent:"root",kind:"action",label:"Visible",aliases:[],action:"never-run"}
    }
    menu.itemOrder=["root","group","child","guarded","visible"]
    menu.pathCache=({}); menu.rowsLoaded=true; menu.whenResults=({})
    var ctx={scope:"",sub:"",settings:{confirmDestructive:true}}
    var rows=menu.catalog(ctx)
    check(rows.length===1 && rows[0].id==="visible","unknown guards and their descendants are excluded")
    menu.whenResults={group:true,guarded:false}
    rows=menu.catalog(ctx)
    check(rows.some(r=>r.id==="child") && !rows.some(r=>r.id==="guarded"),"resolved visibility respected")
    ctx.sub="group"
    rows=menu.catalog(ctx)
    check(rows.length===1 && rows[0].id==="child","subtree scope respected")
    menu.whenResults={group:false,guarded:true}
    check(menu.catalog(ctx).length===0,"ancestor becoming unavailable removes descendants")

    // Self-link cycle with reachable sibling action, in both declaration orders
    function idsOf(rows) { return rows.map(function(r){ return r.id }).sort().join(",") }
    menu.items = {
      root:{id:"root",parent:"",kind:"menu",label:"Root",aliases:[]},
      a:{id:"a",parent:"root",kind:"menu",label:"A",aliases:[]},
      "a.loop":{id:"a.loop",parent:"a",kind:"link",target:"a",label:"Loop",aliases:[]},
      "a.sub":{id:"a.sub",parent:"a",kind:"menu",label:"Sub",aliases:[]},
      "a.sub.go":{id:"a.sub.go",parent:"a.sub",kind:"action",label:"Go",aliases:[],action:"never-run"}
    }
    menu.whenResults=({}); menu.pathCache=({}); ctx.sub=""
    menu.itemOrder=["root","a","a.loop","a.sub","a.sub.go"]
    check(idsOf(menu.catalog(ctx))==="a,a.loop,a.sub,a.sub.go","self-link before reachable sibling stays visible")
    menu.itemOrder=["root","a","a.sub","a.sub.go","a.loop"]
    check(idsOf(menu.catalog(ctx))==="a,a.loop,a.sub,a.sub.go","self-link after reachable sibling gives identical result")

    // Mutual cycle with reachable action
    menu.items = {
      root:{id:"root",parent:"",kind:"menu",label:"Root",aliases:[]},
      x:{id:"x",parent:"root",kind:"menu",label:"X",aliases:[]},
      "x.toY":{id:"x.toY",parent:"x",kind:"link",target:"y",label:"To Y",aliases:[]},
      y:{id:"y",parent:"root",kind:"menu",label:"Y",aliases:[]},
      "y.toX":{id:"y.toX",parent:"y",kind:"link",target:"x",label:"To X",aliases:[]},
      "y.act":{id:"y.act",parent:"y",kind:"action",label:"Act",aliases:[],action:"never-run"}
    }
    menu.itemOrder=["root","x","x.toY","y","y.toX","y.act"]
    menu.whenResults=({}); menu.pathCache=({})
    check(idsOf(menu.catalog(ctx))==="x,x.toY,y,y.act,y.toX","mutual cycle with reachable action stays visible")

    // Depth-32 bounded chain gives identical results regardless of itemOrder
    var chainItems = { root:{id:"root",parent:"",kind:"menu",label:"Root",aliases:[]} }
    var chainOrder = ["root"]
    for (var n = 0; n < 34; n++) {
      var mid = "m" + n
      chainItems[mid] = {id:mid,parent:"root",kind:"menu",label:mid,aliases:[]}
      chainOrder.push(mid)
      if (n < 33) {
        var lid = mid + ".next"
        chainItems[lid] = {id:lid,parent:mid,kind:"link",target:"m" + (n + 1),label:lid,aliases:[]}
        chainOrder.push(lid)
      } else {
        chainItems["m33.act"] = {id:"m33.act",parent:"m33",kind:"action",label:"Leaf",aliases:[],action:"never-run"}
        chainOrder.push("m33.act")
      }
    }
    menu.items = chainItems; menu.itemOrder = chainOrder; menu.whenResults=({}); menu.pathCache=({})
    var fwd = idsOf(menu.catalog(ctx))
    menu.itemOrder = ["root"].concat(chainOrder.slice(1).reverse())
    var rev = idsOf(menu.catalog(ctx))
    check(fwd === rev && fwd.indexOf("m33.act") >= 0 && fwd.indexOf("m0,") < 0,"depth-bounded chain is order-independent")

    // Prototype-collision names do not throw or drop the catalog
    menu.items = {
      root:{id:"root",parent:"",kind:"menu",label:"Root",aliases:[]},
      "constructor":{id:"constructor",parent:"root",kind:"menu",label:"Ctor",aliases:[]},
      "constructor.child":{id:"constructor.child",parent:"constructor",kind:"action",label:"Child",aliases:[],action:"never-run"},
      "toString":{id:"toString",parent:"root",kind:"action",label:"ToStr",aliases:[],action:"never-run"},
      "__proto__.leaf":{id:"__proto__.leaf",parent:"__proto__",kind:"action",label:"ProtoLeaf",aliases:[],action:"never-run"},
      "ok":{id:"ok",parent:"root",kind:"action",label:"Ok",aliases:[],action:"never-run"}
    }
    menu.itemOrder=["root","constructor","constructor.child","toString","__proto__.leaf","ok"]
    menu.whenResults=({}); menu.pathCache=({})
    var protoIds = idsOf(menu.catalog(ctx))
    check(protoIds.indexOf("constructor.child") >= 0 && protoIds.indexOf("toString") >= 0 && protoIds.indexOf("ok") >= 0,"prototype-collision names survive catalog enumeration")

    console.log("PASS catalog guards and scopes"); Qt.quit()
  } }
}
''')
    env=dict(os.environ,HOME=str(work),OMARCHY_PATH=str(work/'absent'),XDG_RUNTIME_DIR=str(work),QT_QPA_PLATFORM='offscreen',QT_QPA_PLATFORMTHEME='generic',QT_QUICK_BACKEND='software',QML_IMPORT_PATH=str(work))
    env.pop('DISPLAY',None);env.pop('WAYLAND_DISPLAY',None)
    result=subprocess.run(['quickshell','-p',str(work/'shell.qml')],env=env,capture_output=True,text=True,timeout=10)
    output=result.stdout+result.stderr
    assert 'PASS catalog guards and scopes' in output and 'FAIL' not in output,output
    print('PASS catalog: unresolved guards, ancestor visibility, updates and scoped enumeration')
