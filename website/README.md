# Deliuno marketing website — GitHub → NAS
This independent website lives at `website/` in `nicksterg97/xanthi-dispatch-v2`.
Production website: https://deliuno.gr. Application: https://app.deliuno.gr (unmodified).

## Τι αλλάζω στο GitHub;
- `website/site/index.html`: κείμενα, sections, πληροφορίες.
- `website/site/styles.css`: χρώματα, εμφάνιση, mobile layout.
- `website/site/site.js`: μενού, φόρμα email.
- `website/site/assets/`: εικόνες και λογότυπο.

Κάνε commit/push στο main. Το workflow **Deliuno Website CI/CD** ελέγχει τα αρχεία και δημοσιεύει ένα ZIP με SHA-256 στο ανεξάρτητο release `deliuno-website-production`. Η εφαρμογή στο NAS ελέγχει αυτό το release ανά 300s και ενημερώνει το site με ατομική αλλαγή symlink, διατηρώντας την προηγούμενη έκδοση αν η λήψη/επαλήθευση αποτύχει. Το app release παραμένει το GitHub Latest Release.

Οι αλλαγές σε website/site ενημερώνονται αυτόματα. Μεταβολές στο compose, nginx config ή runtime/sync.py απαιτούν χειροκίνητη αντιγραφή και recreate του website application, όχι του dispatch app. Η φόρμα προετοιμάζει email στο info@deliuno.gr, απαιτεί ενεργό mailbox πριν το marketing launch.

## Εφάπαξ εγκατάσταση στο QNAP (GUI)
1. Με File Station αποσυμπίεσε το QNAP ZIP μέσα στο `/share/Container/`. Πρέπει να υπάρχει `/share/Container/deliuno-website/runtime/sync.py`, καθώς και site/index.html και nginx/default.conf.
2. Cloudflare → Networking → Tunnels: δημιούργησε ή χρησιμοποίησε το ιδιαίτερο tunnel `deliuno-website`. Αντέγραψε το δικό του token (όχι του deliuno-nas).
3. Container Station → Applications → Create αν δεν υπάρχει, αλλιώς Recreate/Edit υπάρχον `deliuno-website`. Επικόλλησε το πλήρες compose.yaml. Άλλαξε μόνο REPLACE_WITH_WEBSITE_TUNNEL_TOKEN. Μη διαγράψεις το volume deliuno_site_state αν υπάρχει. Validate → Apply.
4. Έλεγξε τα containers sync, website, cloudflared. Στα logs του sync θα βλέπεις Bootstrap website ready / Published website commit ... ή Website up to date. Αν το GitHub δεν είναι προσωρινά διαθέσιμο, παραμένει η τοπική bootstrap έκδοση ή η τελευταία επιτυχημένη έκδοση.
5. Cloudflare → deliuno-website tunnel → Routes: (κενό subdomain) deliuno.gr → http://website:8080 και www.deliuno.gr → http://website:8080. Διατήρησε το υπάρχον app.deliuno.gr στο διαφορετικό tunnel deliuno-nas. Το www ανακατευθύνεται στο apex με HTTPS.
6. Αφού το domain και το SSL γίνουν Active, έλεγξε https://deliuno.gr από εξωτερικό δίκτυο. Επειδή το site κάνει revalidation, δεν χρειάζεται purge κάθε φορά· αν έχεις δικό σου Cache Rule που κάνει override, βάλε bypass cache για το deliuno.gr και το www.deliuno.gr.
7. Το app, PostgreSQL, backup και τα volumes του xanthi-dispatch-v2 παραμένουν ανέπαφα. Δεν χρειάζεται SSH, port forwarding ή GitHub PAT. Το repository είναι δημόσιο· αν το κάνεις private, ο μηχανισμός public downloads θέλει νέα ρύθμιση.

Το Nginx σερβίρει read-only shared volume. Ο updater δεν έχει πρόσβαση στο Docker socket, δεν εκτελεί κώδικα του release, απορρίπτει traversal, symlinks, oversized και invalid ZIPs. Κράτησε το QNAP package ιδιωτικό όταν συμπληρώσεις το tunnel token.
