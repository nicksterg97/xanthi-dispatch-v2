# Trexantiri — Delivery & Fleet Management

**Rebrand (χωρίς migration):** [DEPLOY-TREXANTIRI.md](DEPLOY-TREXANTIRI.md). Ό,τι τρέχει, το ξέρεις. Το brand αλλάζει, τα υφιστάμενα τεχνικά αναγνωριστικά παραμένουν.

**Υφιστάμενη εγκατάσταση / GitHub CI/CD:** για την ασφαλή πολυκεντρική αναβάθμιση, ακολούθησε το [MIGRATION-FLEETORA.md](MIGRATION-FLEETORA.md). Τα τεχνικά ονόματα xanthi-dispatch-v2 και των volumes μένουν ίδια ώστε να μην χαθεί η σύνδεση στο NAS. Οι παρακάτω αρχικές οδηγίες της V2 διατηρούνται ως ιστορικό εγκατάστασης, όχι ως απαίτηση δημιουργίας νέου container.
Πλήρης έκδοση του υπάρχοντος Pro με PostgreSQL 16, Docker, χάρτη OpenFreeMap/MapLibre, offline Python wheels και προαιρετικό GitHub CI/CD. Όλα τα βήματα στον NAS γίνονται από QTS File Station και Container Station. Δεν χρειάζεται SSH, Docker socket, privileged container ή GitHub self-hosted runner.

## 1. Νέα εγκατάσταση — ασφαλής δοκιμή δίπλα στο παλιό app
Το νέο project χρησιμοποιεί **άλλο όνομα, port 8791 και ξεχωριστά volumes**. Δεν διαγράφει ή αλλάζει το παλιό xanthi-dispatch-pro και τη βάση του. Ξεκινά με κενή PostgreSQL. Αν επιθυμείς δεδομένα από το παλιό, πρώτα κράτα backup, δοκίμασε restore σε ξεχωριστή DB, και μετά κάνε migration (βλ. §7). Μην διαγράψεις την παλιά εφαρμογή ή τα volumes. Τα credentials στα έτοιμα νέα YAML είναι ανεξάρτητα από το παλιό project.

1. Κατέβασε **Xanthi-Dispatch-QNAP-v2.zip** και **Xanthi-Dispatch-QNAP-v2.yml** στον υπολογιστή.
2. QTS → File Station → shared folder **Container**. Ανέβασε το ZIP εκεί. Διάλεξε Extract here (ή κάνε extract στον PC και ανέβασε όλο τον extracted φάκελο).
3. Βεβαιώσου ότι υπάρχει ακριβώς `/share/Container/xanthi-dispatch-v2/app/main.py` καθώς και οι φάκελοι `runtime`, `wheelhouse/amd64`, `wheelhouse/arm64`, `db-init`, `backups`. ΜΗ δημιουργήσεις διπλό folder `xanthi-dispatch-v2/xanthi-dispatch-v2`.
4. Container Station 3 → Applications → Create. Application name **xanthi-dispatch-v2**. Άνοιξε το ξεχωριστό ιδιωτικό YAML με text editor, αντέγραψε **όλο** και επικόλλησε στο YAML editor. Όχι το example YAML που έχει placeholders. Αν το πραγματικό share path είναι διαφορετικό, άλλαξε όλες τις διαδρομές /share/Container.
5. Πάτησε Validate YAML και Create. Δεν χρειάζεται να ανοίξεις terminal ή να εκτελέσεις pip.
6. App, db, backup containers θα ξεκινήσουν (η πρώτη εκκίνηση εγκαθιστά 35 pinned packages από το offline wheelhouse, θέλει λίγο χρόνο). App → Logs: αναμένονται `Installing pinned packages from bundled wheels (offline).` και `Application healthy.`. Τα επόμενα restart επαναχρησιμοποιούν τη cache. Απαιτείται NAS Linux x86_64 ή aarch64 με Docker images Python 3.12/postgres:16. Δεν υποστηρίζει 32-bit ARM.
7. Από το Tailscale: `http://100.70.255.0:8791/` (η προηγούμενη γνωστή IP του NAS· αλλιώς χρησιμοποίησε την τρέχουσα IP του). Από το LAN: `http://NAS_LAN_IP:8791/`. Health: `/health`.
8. Username **admin**. Ο προσωρινός κωδικός είναι το πεδίο INITIAL_ADMIN_PASSWORD στο ξεχωριστό ιδιωτικό YAML. Το πρώτο login απαιτεί αλλαγή. Μην δημοσιεύεις το YAML, περιέχει κωδικούς. Αν κάνεις Recreate στο ίδιο app, κράτησε αμετάβλητους τους DB passwords και τα named volumes.
9. Αν θέλεις ξανά την 8790, πρώτα σταμάτησε την παλιά εφαρμογή (όχι Remove volumes), μετά Recreate **V2** και άλλαξε ακριβώς `8791:8080` σε `8790:8080`. Το νέο app δεν κάνει αυτόματη migration των παλιών δεδομένων.

Τα αρχικά Docker images μπορεί να πρέπει να ληφθούν από Docker Hub. Η εγκατάσταση των Python dependencies δεν χρειάζεται σύνδεση προς PyPI· για χάρτες χρειάζεται Internet στον browser, για CI χρειάζεται εξερχόμενη HTTPS προς GitHub από τον NAS.

## 2. Χάρτες
- Ο βασικός χάρτης είναι **OpenFreeMap Liberty** μέσω MapLibre GL JS 5.12.0. Η MapLibre JS/CSS και τα license notices βρίσκονται τοπικά στο app/static/vendor (δεν εξαρτώνται από CDN). Τα διανυσματικά tiles/sprite/glyphs προέρχονται από https://tiles.openfreemap.org, όχι από tile.openstreetmap.org που έδινε 403. Attribution αποδίδεται από τη χαρτογραφική υπηρεσία.
- Η υπηρεσία OpenFreeMap διαθέτει δημόσιο endpoint χωρίς key. Δεν πρόκειται για SLA ή εγγύηση διαθεσιμότητας. Για παραγωγή αξιολόγησε SLA/self-hosted tiles ή πάροχο με εμπορική συνδρομή. Ο χάρτης χρειάζεται browser με WebGL 2/graphics acceleration και πρόσβαση στο OpenFreeMap. Το 403 του παλιού raster server δεν επαναχρησιμοποιείται ή παρακάμπτεται.
- Έχεις ενεργούς διανομείς σε βάρδια, διαθέσιμους/σε διανομή/παλιό GPS, και όλα τα ενεργά καταστήματα με συντεταγμένες. Η επιλογή παραγγελίας φιλτράρει το κατάστημα. Το map instance και οι markers παραμένουν μεταξύ refresh.
- Προαιρετικός MapTiler raster map: θέσε MAPTILER_API_KEY στο app environment με κατάλληλη browser key και επιτρεπόμενο origin/πρόγραμμα για εμπορική χρήση. Χρησιμοποιείται από MapLibre ως raster source, απαιτεί επίσης WebGL 2.
- Αν δεν ανοίγει ο χάρτης, άνοιξε Chrome DevTools → Network και δες αν https://tiles.openfreemap.org/styles/liberty επιστρέφει 200, αν υπάρχουν blocked-by-client/CSP/SSL/graphics errors. Έλεγξε από άλλο browser. Αν εμφανίζεται πρόβλημα WebGL, ενεργοποίησε hardware acceleration ή δοκίμασε διαφορετικό browser.
- Η θέση από browser GPS και οι Web Push ειδοποιήσεις χρειάζονται HTTPS. Το ιδιωτικό Tailscale HTTP είναι μόνο για δοκιμή χωρίς πραγματικά προσωπικά δεδομένα.

## 3. GitHub CI/CD: προαιρετικό, χωρίς SSH στον NAS
Το workflow `.github/workflows/release.yml` δημοσιεύει source releases σε ιδιωτικό GitHub repository, μετά από unit tests, import και syntax checks. Ο supervisor του app τρέχει ως UID 10001, ελέγχει το GitHub Releases κάθε 5 λεπτά όταν ενεργοποιηθεί, κατεβάζει ZIP/checksum, επικυρώνει τύπους/μέγεθος/paths, τρέχει tests και κάνει restart μόνο της διεργασίας της εφαρμογής. Δεν έχει mount του Docker socket και δεν έχει δικαίωμα επανεκκίνησης άλλων containers ή ανάγνωσης προσωπικών NAS shares. Ο προσωρινός root launcher αλλάζει UID/GID πριν από pip, release processing ή uvicorn. Μόνο το app code θα αναβαθμίζεται αυτόματα· όχι PostgreSQL, images, supervisor, compose YAML, Python wheels ή αλλαγές schema/dependencies. Αν μια release δεν γίνει healthy, κρατά την προηγούμενη έκδοση. Δεν είναι database rollback.

**Α. Repository**
1. Στον PC κάνε extract το project. Άνοιξε GitHub Desktop (https://desktop.github.com/) → File → Add local repository. Επίλεξε τον φάκελο που περιέχει app/, .github/ και compose-qnap.example.yml (αν δεν έχει repo, επέλεξε Create repository here).
2. Commit και Publish repository ως **Private**, π.χ. `xanthi-dispatch-v2`, branch `main`. Χρησιμοποίησε Git/GitHub Desktop (όχι drag όλων των files στο github.com), για να εφαρμοστεί .gitignore. Το Git αγνοεί wheelhouse/, backups/, πραγματικά secrets, dumps, .env, private keys. Το ξεχωριστό έτοιμο YAML είναι εκτός ZIP και **δεν ανεβαίνει στο repository**. Το repo έχει μόνο YAML templates με τυπικά placeholders.
3. Actions → CI and NAS release → Run workflow (main), ή push στο main. Δες ότι δημιουργήθηκε release `deploy-<run>-<attempt>` με app-release.zip και app-release.sha256. Αν το repository δεν επιτρέπει write του GITHUB_TOKEN για contents, έλεγξε Settings → Actions → General και την πολιτική organization. Μην δώσεις περισσότερα permissions από όσα χρειάζονται.

**Β. Token μόνο για read**
GitHub → Settings λογαριασμού → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token.
- Name: trexantiri-nas-release-reader
- Expiration: π.χ. 90 days (βάλε υπενθύμιση για ανανέωση).
- Repository access: Only select repositories → xanthi-dispatch-v2.
- Repository permissions → Contents: **Read-only** (Metadata read είναι αυτόματο).
- Generate token και αντίγραψέ το μόνο σε ιδιωτικό χώρο.
Μη χρησιμοποιήσεις classic full-access token. Το token δεν πρέπει να βρίσκεται σε GitHub Actions secrets ή στον κώδικα· χρησιμοποιείται μόνο από το NAS για ανάγνωση της private release μέσω GitHub API. Ο GitHub-hosted runner χρησιμοποιεί το δικό του προσωρινό GITHUB_TOKEN.

**Γ. Container Station**
Applications → xanthi-dispatch-v2 → Edit dropdown → Recreate. Κράτησε ακριβώς τα υπάρχοντα volumes, DB passwords και υπόλοιπες ρυθμίσεις. Στο app environment άλλαξε μόνο:
```yaml
GITHUB_REPOSITORY: "YOUR_GITHUB_USERNAME/xanthi-dispatch-v2"
GITHUB_READ_TOKEN: "YOUR_FINE_GRAINED_READ_ONLY_TOKEN"
UPDATE_INTERVAL_SECONDS: "300"
USE_BUNDLED_APP: "false"
```
Validate και Update. Logs: `GitHub automatic updates enabled.` και `Release healthy: release-...`. Ο runner δημοσιεύει release στα GitHub Releases, ο NAS την τραβά με HTTPS. Δεν ανοίγει inbound port για CI.
- Από τότε, κάθε push στο main προκαλεί checks και νέα release. Ο NAS την παίρνει περίπου μέσα σε 5 λεπτά (συν χρόνο CI), με μικρό app downtime στο switch.
- Μια έκδοση που αλλάζει requirements.txt ή schema.sql απορρίπτεται από τον updater όσο παραμένει το παλιό lock/schema. Για αλλαγές απαιτείται νέο offline wheelhouse/backup/migration και χειροκίνητο Recreate. Άλλαξε μόνο trusted code από trusted main. Ακόμη και χωρίς Docker socket, κακόβουλος κώδικας στο private repo θα μπορούσε να διαβάσει τη DB της εφαρμογής· ενεργοποίησε 2FA, αυστηρά δικαιώματα, branch protection/reviews και κράτησε token read-only.
- Δεν χρησιμοποιείται signing με ανεξάρτητο κλειδί: SHA256 ελέγχεται έναντι του release asset και GitHub digest (όταν υπάρχει), trust boundary είναι ο ίδιος ο GitHub repo owner/Actions. Μην αποδέχεσαι άγνωστα workflows/PRs.
- Αν ο NAS δεν μπορεί να επικοινωνήσει με api.github.com, η υπάρχουσα εφαρμογή συνεχίζει. Άλλαξε/ανανέωσε το token με Recreate της ίδιας εφαρμογής. Για να σταματήσουν τα updates, άδειασε το GITHUB_READ_TOKEN. Το app διατηρεί την τελευταία έγκυρη release.
- Για προσωρινό fallback στο αρχικό τοπικό source folder, Recreate με `USE_BUNDLED_APP: "true"`. Αυτό αγνοεί ενεργή release και σταματά polling. Ξανά false για επαναφορά κανονικής ροής. Μην αντικαθιστάς schema/requirements χωρίς backup.
- Αν θέλεις επιστροφή σε παλιότερη έκδοση μετά από healthy αλλά λάθος business change: git revert στο main, push ώστε να εκδοθεί νέα release. Το health check δεν ελέγχει συνολικά business correctness.

## 4. Μελλοντική δημόσια πρόσβαση μέσω Cloudflare
Πρώτα βεβαιώσου για λειτουργία σε LAN/Tailscale, μετά μπορείς να εκθέσεις **μόνο** το app.
1. Πρόσθεσε το domain στο Cloudflare και ενεργοποίησε DNS.
2. Cloudflare One → Networking → Tunnels → Create tunnel → Cloudflared → Docker. Κράτησε ιδιωτικά το token. Route → Published application: subdomain app, πραγματικό domain, HTTP service `app:8080`.
3. Χρησιμοποίησε `compose-qnap-cloudflare.example.yml` ως αναφορά για Recreate της **ίδιας** εφαρμογής. Αντιγράφεις τους πραγματικούς υφιστάμενους DB/admin κωδικούς από το ιδιωτικό προηγούμενο YAML. Θέτεις PUBLIC_URL=https://app.your-domain.gr, COOKIE_SECURE=true, TRUST_CLOUDFLARE=true, πραγματικό TUNNEL_TOKEN, VAPID_EMAIL και τα ίδια GitHub settings αν χρειάζονται. Το public app port αφαιρείται, έτσι δεν χρησιμοποιείς τοπικό HTTP για login μετά. Η DB παραμένει private στο Docker network. Μην κάνεις publish admin UI του NAS, Home Assistant ή PostgreSQL. Μην ανοίγεις router ports.
4. Cloudflare: bypass cache για το hostname, HTTPS, χωρίς να βάλεις Access σε ολόκληρο το domain αν χρειάζεσαι Traccar Client/push με application-auth. Το Cloudflare τερματίζει TLS και cloudflared συνδέεται από μέσα. Πριν από πραγματικούς πελάτες χρειάζονται security, privacy, GDPR, uptime και load tests.
5. GPS background: χρησιμοποίησε τον υπάρχοντα μηχανισμό Traccar Client που στέλνει προς /gps, όχι ξεχωριστό Traccar server. Το app δημιουργεί το URL/identifier ανά driver. Απαιτεί δοκιμή πραγματικής κινητής συσκευής, HTTPS, push permissions. Στο HTTP IP του NAS η γεωεντόπιση browser μπορεί να είναι απενεργοποιημένη. 
6. Το NAS είναι προσωπική υποδομή. Δεν προτείνεται ως μακροπρόθεσμο production για τρίτους χωρίς ξεχωριστή απομόνωση, offsite backups, επαγγελματική σύνδεση/UPS, ενημερώσεις και συμφωνημένη πολιτική ασφάλειας/διαθεσιμότητας. Δεν δημιουργούμε δημόσιο δικαίωμα πρόσβασης προσωπικών αρχείων.

## 5. Backups
Το backup service δημιουργεί αρχικό dump και κάθε 24 ώρες σε Container/xanthi-dispatch-v2/backups (14 ημέρες). Δες logs του backup και ότι δημιουργούνται .dump. Τα δεδομένα μένουν στο named PostgreSQL volume. Κράτα encrypted off-NAS αντίγραφα, περιορισμένη πρόσβαση και δοκίμασε αποκατάσταση. Μην ανεβάσεις dumps, credentials, πραγματικά δεδομένα πελατών ή GPS στο GitHub.
ΠΡΟΣΟΧΗ: μη διαγράψεις volumes όταν κάνεις Recreate. Τα data volumes ανήκουν στο όνομα του Compose application, γι' αυτό χρησιμοποίησε το ίδιο όνομα για updates.

## 6. Troubleshooting
- YAML: Ο έτοιμος ξεχωριστός YAML έχει επικυρωθεί με Docker Compose. Το QNAP έχει δικό του validator· σε αποτυχία στείλε το ακριβές error, χωρίς passwords/token. Βεβαιώσου ότι όλα τα paths υπάρχουν και ότι το port 8791 είναι ελεύθερο.
- App: QTS Container Station → Containers → xanthi-dispatch-v2-app-1 → Logs. Αν δείχνει missing wheel, έλεγξε ότι ανέβηκε όλο το extracted wheelhouse. Εάν το host architecture είναι 32-bit ARM, δεν υποστηρίζεται.
- DB: db logs και health. Εάν υπάρχει volume από αποτυχημένη αρχική δημιουργία, μην το διαγράψεις πριν επιβεβαιώσεις ότι είναι νέο/άδειο. Τα environment passwords δεν αλλάζουν υπάρχουσα PostgreSQL αυτόματα.
- Store/driver GPS: πραγματικές θέσεις εμφανίζονται μόνο αν ο διανομέας είναι σε βάρδια και στέλνει θέση. Ο χάρτης δεν δημιουργεί ψεύτικα σημεία. Πρόσθεσε πραγματικό test store με lat/lon ή δοκιμαστικό store με δηλωμένα dummy δεδομένα.
- Map: browser DevTools και provider (βλ. §2). Το API `/api/state` δίνει provider και όχι προσωπικά secrets χαρτών.
- CI: GitHub Actions run και Releases, μετά app Logs. Update polling δεν χρειάζεται SSH.

## 7. Μεταφορά παλιάς βάσης (μόνο εφόσον υπάρχουν πραγματικά δεδομένα)
Η έκδοση V2 έχει ακριβώς το ίδιο schema.sql, οπότε μπορεί να χρησιμοποιηθεί συμβατό PostgreSQL 16 custom-format dump. Κράτησε την παλιά εγκατάσταση και όλα τα backups. Το να δείξεις νέο YAML σε παλιό volume με διαφορετικούς κωδικούς **δεν είναι migration**.
Ασφαλής πορεία: πάρε φρέσκο verified dump από την παλιά εφαρμογή, σταμάτα writes πριν το τελικό dump, δοκίμασε restore σε ξεχωριστή DB, έλεγξε users, sessions, tracker tokens/VAPID, μετά κάνε cutover. Εάν χρησιμοποιείς παλιό PostGIS variant ή άλλο schema, απαιτείται έλεγχος. Δεν περιλαμβάνεται αυτόματη διαγραφή/restore ώστε να μην κινδυνεύσουν υπάρχοντα δεδομένα. Ζήτησε απευθείας οδηγίες με το συγκεκριμένο backup πριν το κάνεις (μπορεί να γίνει με Execute στο QNAP UI).
