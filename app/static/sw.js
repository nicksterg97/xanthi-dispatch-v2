self.addEventListener("install",e=>self.skipWaiting());
self.addEventListener("activate",e=>e.waitUntil(self.clients.claim()));
self.addEventListener("push",e=>{let d={};try{d=e.data.json()}catch{}e.waitUntil(self.registration.showNotification(d.title||"Deliuno",{body:d.body||"Νέα ενημέρωση. Ελέγξτε όταν είστε σταματημένοι.",icon:"/static/icon192.png?v=deliuno1",tag:"delivery-"+(d.order_id||"new"),data:{url:"/"}}))});
self.addEventListener("notificationclick",e=>{e.notification.close();e.waitUntil(self.clients.matchAll({type:"window",includeUncontrolled:true}).then(list=>{for(let c of list){if(new URL(c.url).origin===self.location.origin){return c.focus()}}return self.clients.openWindow("/")}))});
