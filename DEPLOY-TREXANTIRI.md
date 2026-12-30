# Trexantiri — rebrand and public HTTPS on QNAP

Το Trexantiri (πρώην Fleetora) είναι το ίδιο προϊόν. Δεν χρειάζεται νέα εφαρμογή,
migration, αλλαγή database, role, volume, session, password, GitHub repository ή
release asset. Το `xanthi-dispatch-v2` παραμένει το υπάρχον Compose application
και GitHub slug. Οι παλιές SQL migrations διατηρούνται αμετάβλητες.
Τα παλιά προεπιλεγμένα ονόματα του platform admin εμφανίζονται με το νέο brand
χωρίς αλλαγή αποθηκευμένων δεδομένων. Τα ονόματα πελατών παραμένουν όπως είναι.

## 1. GitHub release
Περίμενε επιτυχημένο CI και νέο tested release στο main. Ο NAS updater
ελέγχει κάθε 300 δευτερόλεπτα, εφόσον το GitHub integration είναι ενεργό.
Στα logs αναζήτησε `Release healthy` και στο παλιό ιδιωτικό URL
`/health` πρέπει να δεις `"product":"Trexantiri","tenant_mode":true`.
Ανανέωσε το browser (Ctrl+F5). Δεν χρειάζεται Recreate μόνο για το brand.

## 2. Domain / IONOS / Cloudflare
1. Κατοχύρωσε διαθέσιμο domain στο όνομά σου, μόνο εφόσον έχεις ελέγξει
   την τιμή αγοράς, ανανέωσης και τυχόν εμπορικό σήμα. Το trexantiri.gr
   χρησιμοποιείται ήδη· μην υποθέσεις ότι οποιοδήποτε άλλο domain είναι διαθέσιμο.
2. Πρόσθεσε το πραγματικό domain στο Cloudflare Free. Κράτησε τις υπάρχουσες
   DNS εγγραφές, σύγκρινέ τες με IONOS (ιδίως email), και χρησιμοποίησε DNS only
   για CNAME email/verification. Μην προσθέσεις IP του NAS.
3. Αν είναι ενεργό DNSSEC, αφαίρεσε το παλιό DS στον registrar πριν αλλάξεις
   nameservers. IONOS → Domains & SSL → γρανάζι → Name Server → Use Custom
   Name Servers. Βάλε ΜΟΝΟ τους δύο nameservers που δίνει το Cloudflare για
   αυτό το domain (όχι nameservers άλλου domain). Περίμενε Active.
4. Cloudflare → Networking → Tunnels → Create tunnel → Docker.
   Όνομα: trexantiri-nas. Κράτησε το token ιδιωτικό στον NAS.
5. Cloudflare → Tunnel → Routes → Published application:
   subdomain `app`, domain το δικό σου, HTTP service `app:8080`, κενό path.
   Το route δημιουργεί αυτόματα το proxied DNS record. Μην δημοσιεύσεις
   QNAP management, PostgreSQL, Home Assistant ή άλλα services.
6. Στο QNAP, πάρε ελεγμένο backup και αποθήκευσε το προηγούμενο YAML τοπικά.
   Recreate της ίδιας εφαρμογής, χωρίς διαγραφή volumes. Χρησιμοποίησε
   `compose-qnap-cloudflare.example.yml` ως αναφορά, **όχι ως αυτούσια
   αντικατάσταση** του ιδιωτικού YAML. Διατήρησε πραγματικές ρυθμίσεις DB,
   SUPER_ADMIN_*, SMTP_*, GitHub, backup role, mounts και volumes.
   Πρόσθεσε cloudflared με το πραγματικό token και όρισε στο app:
   MULTI_TENANT=true, COOKIE_SECURE=true, TRUST_CLOUDFLARE=true,
   PUBLIC_URL=https://app.<δικό σου domain>. Αφαίρεσε το host port mapping
   8791:8080, ώστε να μην υπάρχει direct HTTP bypass. Το Tailscale παραμένει
   για διαχείριση NAS. Αν αποτύχει, αφαίρεσε το public route και επανάφερε
   το προηγούμενο YAML **χωρίς διαγραφή volumes**.
7. Έλεγξε από mobile data χωρίς Tailscale: HTTPS, /health, login/logout με
   διαφορετικούς tenants και δοκιμαστικά δεδομένα, GPS και email. Μην βάλεις
   Cloudflare Access μπροστά σε εφαρμογή που πρέπει να εξυπηρετεί tracker
   requests, εκτός αν σχεδιάσεις συμβατή auth εξαίρεση. Bypass cache για
   το app hostname. Browser GPS στο παρασκήνιο/κλειδωμένο κινητό δεν είναι
   εγγυημένο. Πριν από πραγματικούς πελάτες χρειάζονται τελικοί έλεγχοι
   ασφάλειας, απομόνωσης tenants, ιδιωτικότητας και αποκατάστασης backup.

## 3. Email
Μόλις υπάρχει ενεργό domain και πραγματικό mailbox ή SMTP relay,
όρισε SMTP_HOST, SMTP_PORT, SMTP_SECURITY, SMTP_USERNAME, SMTP_PASSWORD,
SMTP_FROM και PUBLIC_URL στο υπάρχον YAML. Βλ. DEPLOY-MULTITENANT-EMAIL.md.
Μην καταχωρίσεις κανένα token ή password στο GitHub.
