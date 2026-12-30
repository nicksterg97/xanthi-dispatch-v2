# Trexantiri — ιστορικός οδηγός αναβάθμισης QNAP

**Αν το multi-tenant είναι ήδη ενεργό, μην επαναλάβεις τη migration.** Για το rebrand και HTTPS βλ. [DEPLOY-TREXANTIRI.md](DEPLOY-TREXANTIRI.md). Το όνομα αυτού του αρχείου παραμένει για συμβατότητα παλιών συνδέσμων.

Το brand γίνεται **Trexantiri — Fleet & Delivery Management**. Η ίδια εφαρμογή, το ίδιο repository, η ίδια PostgreSQL και τα ίδια volumes παραμένουν. Δεν απαιτείται νέο NAS application, νέο wheelhouse ή νέο ZIP project. Το repository slug, το app path και τα volume names είναι τεχνικά αναγνωριστικά συμβατότητας.

## 1. GitHub CI/CD (πρώτα)

- Εξέτασε το pull request και περίμενε πράσινα tests πριν από το merge στο main.
- Το υφιστάμενο workflow δημοσιεύει νέα release. Ο υπάρχων updater ελέγχει κάθε 300 s, χωρίς SSH.
- Στα logs επιβεβαίωσε `Release healthy` για τη Trexantiri και άνοιξε `http://100.70.255.0:8791/health` (ή το πραγματικό LAN/HTTPS URL). Πρέπει να επιστρέψει `"product":"Trexantiri","tenant_mode":false`. Το υπάρχον κέντρο συνεχίζει κανονικά.
- Η εφαρμογή υποστηρίζει το παλιό schema και το νέο. Το `app/schema.sql` και requirements.txt ΔΕΝ άλλαξαν, επομένως δεν παρακάμπτεται ο μηχανισμός του updater. Η migration δεν τρέχει αυτόματα.
- **Μην κάνεις merge άλλη αλλαγή όσο διαρκεί η migration.** Το repository είναι δημόσιο τη στιγμή της προετοιμασίας: συνιστάται Private αν γίνει εμπορικό προϊόν. Μην βάλεις credentials, dumps ή GPS στο GitHub. Αν έχεις μοιραστεί παλιό PAT, ανάκλησέ το και χρησιμοποίησε νέο fine-grained Contents: Read-only στον NAS.

## 2. Μία φορά — backup και προστασία rollback

Προγραμμάτισε παράθυρο συντήρησης χωρίς πραγματικούς χρήστες. Δεν απαιτείται SSH, αλλά τα παρακάτω SQL/backup commands εκτελούνται στο web UI του Container Station (**Containers → Execute**, interactive terminal). Μην κάνεις Remove Application ή Delete volumes.

1. Σταμάτησε το `app` και τυχόν `cloudflared` container. Άφησε DB και backup ενεργά προσωρινά. Στο backup container → Execute → `sh`:

   ```sh
   umask 077
   pg_dump -Fc -f /backups/pre-trexantiri-multicenter.dump
   pg_restore -l /backups/pre-trexantiri-multicenter.dump
   ```

   Έλεγξε ότι ολοκληρώθηκαν χωρίς σφάλματα. Κατέβασε το dump από File Station, σε ασφαλή αποθήκευση εκτός NAS. Κράτησε το προηγούμενο YAML και το πλήρες αρχικό app folder.
   Το catalog check δεν ισοδυναμεί με restore test: δοκίμασε restore σε ξεχωριστή δοκιμαστική βάση πριν προχωρήσεις (ποτέ πάνω στη live DB). Αν δεν μπορείς, σταμάτα εδώ.

2. Σταμάτησε το backup container. Μην σταματήσεις τη DB.
3. Το παλιό bundled app δεν είναι συμβατό με τη νέα RLS DB. **Πριν τη migration**, κατέβασε το `app-release.zip` και checksum της ήδη δοκιμασμένης release από GitHub Releases. Επαλήθευσε SHA256 στον PC, κάνε extract και από File Station αντικατάστησε μόνο το περιεχόμενο του `/share/Container/xanthi-dispatch-v2/app/` με τον φάκελο `app/` της release (όχι διπλό app/app). Κράτησε το προηγούμενο αντίγραφο. Έτσι και το bundled fallback είναι Trexantiri. Δεν αλλάζεις runtime, wheelhouse, volumes, DB-init ή port.
4. Έλεγξε ότι το `app/schema.sql` και `app/requirements.txt` είναι ίδια με πριν. Μην αντικαθιστάς το app με ZIP άλλης release.

## 3. PostgreSQL migration (ρητή και ατομική)

Στο DB container → Execute, άνοιξε interactive psql:

```sh
psql -U postgres -d dispatch -v ON_ERROR_STOP=1
```

Άνοιξε στο GitHub το `migrations/001-multi-center.sql`, Raw, και επικόλλησε **ολόκληρο** στο psql. Η transaction προσθέτει center IDs, περιορισμούς cross-center και PostgreSQL RLS, μεταφέρει το αρχικό περιεχόμενο στο κέντρο 1 και αφήνει τον παλιό admin ως διαχειριστή του κέντρου. Ελέγχεις ότι η τελευταία εντολή είναι `COMMIT` χωρίς error. Αν προκύψει error, `ROLLBACK;`, μην συνεχίσεις με επόμενα βήματα μέχρι να διορθωθεί.

Δημιουργείται ξεχωριστός χρήστης backup με read-only πρόσβαση σε όλα τα κέντρα (BYPASSRLS μόνο στο backup). Στο **ίδιο psql**, όρισε έναν ισχυρό, μοναδικό κωδικό:

```text
\password dispatch_backup
\q
```

Ο κωδικός δεν πρέπει να καταχωριστεί στο GitHub. Τα active sessions ακυρώνονται και οι χρήστες ξανασυνδέονται.

## 4. Container Station Recreate — ίδια εφαρμογή, ίδια volumes

Στο υπάρχον YAML, στην ενότητα `services.app.environment` πρόσθεσε:

```yaml
SUPER_ADMIN_USERNAME: "platformadmin"
SUPER_ADMIN_PASSWORD: "REPLACE_WITH_A_UNIQUE_LONG_PASSWORD"
```

Χρησιμοποίησε δικό σου μοναδικό, τυχαίο κωδικό 16+ χαρακτήρων, διαφορετικό από τον παλιό admin. Αν το username υπάρχει ήδη, διάλεξε άλλο μοναδικό. Το password χρησιμοποιείται μόνο αν δεν υπάρχει ήδη superadmin· στην πρώτη σύνδεση απαιτείται αλλαγή. Μην αλλάξεις τους υπάρχοντες DB κωδικούς. Στην ενότητα `services.backup.environment` άλλαξε **μόνο**:

```yaml
PGUSER: "dispatch_backup"
PGPASSWORD: "REPLACE_WITH_THE_BACKUP_ROLE_PASSWORD"
```

Κάνε Recreate/Validate/Update της **ίδιας** εφαρμογής χωρίς διαγραφή volumes. Η εφαρμογή πρέπει να εκκινήσει με product Trexantiri και tenant_mode true στο /health. Τα logs του backup πρέπει να δείχνουν Backup completed και να υπάρχει πραγματικό νέο dump. Στην πρώτη σύνδεση ως platformadmin ζήτησε αλλαγή προσωρινού κωδικού. Μετά μπορείς να αφαιρέσεις το bootstrap password από το YAML σε προγραμματισμένο Recreate· δεν διαγράφει τον λογαριασμό. Ο παλιός admin συνδέεται με τον δικό του κωδικό και βλέπει μόνο το αρχικό κέντρο.

## 5. Νέα λειτουργία

Super Admin → Κέντρα → Νέο κέντρο: επωνυμία, slug, συντεταγμένες/zoom προεπιλεγμένου χάρτη, όριο ενεργών παραγγελιών ανά οδηγό και πρώτος admin. Ο προσωρινός κωδικός εμφανίζεται μία φορά. Το username πρέπει να είναι μοναδικό σε όλη την πλατφόρμα. Το κέντρο έχει δικό του dashboard, ρόλους, παραγγελίες, καταστήματα, διανομείς, βάρδιες, GPS και αναφορές. Η πλατφόρμα βλέπει συγκεντρωτικούς δείκτες, όχι ονόματα πελατών ή θέσεις GPS. Η απενεργοποίηση κέντρου ακυρώνει τις συνδέσεις και σταματά νέα GPS/αναθέσεις. Τα δεδομένα παραμένουν για επανενεργοποίηση. Δεν υπάρχει αυτόματη χρέωση/τιμολόγηση.

Δοκίμασε δύο κέντρα, δύο διαφορετικά accounts και διαφορετικές παραγγελίες, αναφορές, GPS. Έλεγξε δημιουργία, ανάθεση, αλλαγή κατάστασης, logout/login με διαφορετικό κέντρο, export, backup. Συνιστάται επιπλέον έλεγχος ασφάλειας πριν από κανονική παραγωγή. Το RLS προστατεύει από λάθη queries και cross-tenant IDs, όχι από compromise του backend ή του PostgreSQL superuser.

## 6. Σταθερό HTTPS (μετά την επιτυχή δοκιμή)

- Χρειάζεσαι δικό σου domain με ενεργό Cloudflare DNS (π.χ. `app.example.gr` είναι placeholder).
- Cloudflare Zero Trust → Networks / Tunnels → Create tunnel → Docker. Δημιούργησε public hostname στο πραγματικό domain, ως service HTTP `http://app:8080`.
- Χρησιμοποίησε το `compose-qnap-cloudflare.example.yml` ως αναφορά για να προσθέσεις **μόνο** το service cloudflared στην ίδια εφαρμογή και να προσαρμόσεις το app `COOKIE_SECURE: 'true'`, `PUBLIC_URL: 'https://app.<δικό σου domain>'`, `TRUST_CLOUDFLARE: 'true'`.
- Διατήρησε όλες τις παραπάνω αλλαγές της migration και τα ίδια volumes. Αφαίρεσε το host port mapping του app αν χρησιμοποιείς αποκλειστικά Tunnel (το app είναι τότε προσβάσιμο μέσω του tunnel, όχι απευθείας από το host). Μην ανοίξεις QNAP management/DB ports στο Internet. Το tunnel token μένει μόνο στο NAS.
- Έλεγξε HTTPS από mobile data, login/logout, GPS με συναίνεση κατά ενεργή βάρδια, ειδοποιήσεις και χαρτογραφικό provider. Browser GPS σε κλειδωμένο κινητό δεν είναι εγγυημένο· το υπάρχον Traccar Client είναι η λύση για background GPS όταν OS/permissions το επιτρέπουν. Για web push όρισε έγκυρο VAPID_EMAIL.
- Διατήρησε προστασία λογαριασμών, περιορισμένη πρόσβαση NAS, firmware/container updates, κρυπτογραφημένα off-NAS backup και πολιτική προσωπικών δεδομένων/GPS κατά τη βάρδια. Το HTTPS δεν υποκαθιστά τις δοκιμές ασφαλείας και συμμόρφωσης.

## 7. Rollback

Πριν εκτέλεση migration: μπορείς να μείνεις στο Trexantiri legacy mode ή να επαναφέρεις με παλιό release. Μετά το COMMIT: **ποτέ** παλιό Xanthi Dispatch code πάνω στη νέα DB. Ο updater δεν μπορεί να αναιρέσει SQL migration. Αν πρέπει να αναιρεθεί, σταμάτησε όλα τα writer services και τυχόν tunnel, κράτησε αντίγραφο της νέας DB και κάνε ελεγχόμενο restore του pre-migration dump σε ξεχωριστή βάση/επιβεβαίωσε restore και ιδιοκτησία ως dispatch_app, μετά αλλαγή DB με εγκεκριμένο σχέδιο αποκατάστασης. Δεδομένα που γράφτηκαν μετά το migration μπορεί να χαθούν στο rollback. Μην διαγράψεις τρέχον volume.
