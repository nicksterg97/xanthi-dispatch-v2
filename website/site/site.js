'use strict';
const menu = document.querySelector('.menu-toggle');
const nav = document.getElementById('navigation');
function closeMenu(){menu.setAttribute('aria-expanded','false');nav.classList.remove('open');}
menu.addEventListener('click',()=>{const open=menu.getAttribute('aria-expanded')==='true';menu.setAttribute('aria-expanded',String(!open));nav.classList.toggle('open',!open);});
nav.querySelectorAll('a').forEach(a=>a.addEventListener('click',closeMenu));
document.addEventListener('keydown',e=>{if(e.key==='Escape'){closeMenu();}});
document.getElementById('year').textContent=String(new Date().getFullYear());
document.getElementById('demo-form').addEventListener('submit',e=>{
  e.preventDefault();
  const data = new FormData(e.currentTarget);
  const fields = [['Ονοματεπώνυμο','name'],['Επιχείρηση','company'],['Email','email'],['Μέγεθος στόλου','fleet'],['Μήνυμα','message']];
  const body = 'Καλησπέρα, θα ήθελα μία παρουσίαση του Deliuno.\n\n'+fields.map(([label,key])=>label+': '+String(data.get(key)||'')).join('\n');
  document.getElementById('form-note').textContent='Άνοιξε το πρόγραμμα email σου και πάτησε αποστολή. Η φόρμα δεν στέλνει email αυτόματα.';
  window.location.href='mailto:info@deliuno.gr?subject='+encodeURIComponent('Αίτημα παρουσίασης Deliuno')+'&body='+encodeURIComponent(body);
});
