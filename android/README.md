# Trexantiri Driver — Android APK χωρίς Play Store

## Δοκιμή/εγκατάσταση

1. GitHub → Actions → **Android Driver APK (direct install)** → επιτυχές run → Artifacts → `Trexantiri-Driver-APK`. Κατέβασε το ZIP, αποσυμπίεσε το `Trexantiri-Driver.apk` και έλεγξε προαιρετικά το συνοδευτικό SHA-256. Το artifact είναι διαθέσιμο σε εξουσιοδοτημένους χρήστες GitHub, για 30 ημέρες. Ο διαχειριστής μπορεί να διανείμει το APK μέσω έμπιστου ιδιωτικού καναλιού, χωρίς λογαριασμό GitHub για κάθε διανομέα.
2. Android 8+ με ενημερωμένο Android System WebView. Άνοιξε το APK και επίτρεψε προσωρινά την εγκατάσταση από τη συγκεκριμένη εφαρμογή (browser/διαχειριστή αρχείων). Μετά απενεργοποίησε ξανά αυτή την άδεια. Μην απενεργοποιήσεις Play Protect.
3. Στο Trexantiri Driver καταχώρισε το πραγματικό, έγκυρο HTTPS URL της εγκατάστασης (π.χ. `https://app.example.com`, όχι το παλιό HTTP/Tailscale URL). Δεν υπάρχει προρυθμισμένο domain επειδή δεν έχει επιβεβαιωθεί. Δεν γίνεται αποδεκτό μη ασφαλές HTTP ή μη έγκυρο πιστοποιητικό.
4. Συνδέσου ως διανομέας με τον υπάρχοντα λογαριασμό, άλλαξε τον προσωρινό κωδικό εφόσον ζητηθεί. Πάτησε Έναρξη βάρδιας και δώσε τις άδειες ακριβούς τοποθεσίας και ειδοποιήσεων. Αν η βάρδια είχε ήδη ξεκινήσει, πάτησε Ενεργοποίηση GPS. Άνοιξε Google Maps ή κλείδωσε την οθόνη. Έλεγξε από το web dashboard αν το στίγμα ανανεώνεται.
5. Από τη μόνιμη ειδοποίηση μπορείς να διακόψεις το GPS χωρίς να τερματίσεις τη βάρδια. Στη λήξη βάρδιας ή αποσύνδεση απενεργοποιείται. Απενεργοποιείται επίσης αν ο server κλείσει τη βάρδια/ακυρώσει τη σύνδεση, αλλάξει το server URL, ανακληθεί η άδεια ή δεν υπάρχει επικοινωνία για περίπου 90 δευτερόλεπτα. Ξεκίνησε ξανά από την εφαρμογή μετά την επανασύνδεση. Δεν κάνει restart μετά από reboot ή force stop. Οι περιορισμοί της συσκευής ή εξοικονόμησης ενέργειας μπορούν να τερματίσουν την υπηρεσία.

## Αρχιτεκτονική

Java native Android host + WebView, χωρίς εξάρτηση από Traccar, Capacitor plugin επί πληρωμή ή Firebase. Το ίδιο web UI φορτώνεται από το HTTPS origin. Η γέφυρα AndroidX WebKit περιορίζεται στο συγκεκριμένο origin και main frame, και δεν δέχεται αυθαίρετα URL/credentials από JavaScript. Δεν επιτρέπεται cleartext traffic, mixed content, ανάγνωση τοπικών αρχείων ή παράκαμψη TLS. Η υπηρεσία GPS είναι `location` foreground service που εκκινεί από ορατό Activity κατόπιν ενημέρωσης και άδειας. Δεν ζητείται Always location. Χρησιμοποιεί προσωρινά το υπάρχον cookie και CSRF στη μνήμη και το συγκεκριμένο shift ID (δεν αποθηκεύει GPS ιστορικό ή credentials στο filesystem).

Κάθε ~15 δευτερόλεπτα στέλνει `POST /api/driver/background` (με ή χωρίς πρόσφατο στίγμα) και λαμβάνει μόνο IDs των ανατεθειμένων παραγγελιών του χρήστη. Εμφανίζει τοπικές ειδοποιήσεις νέων αναθέσεων κατά την ενεργή GPS υπηρεσία, όχι push εκτός βάρδιας. Ο server απαιτεί session, CSRF, driver role, tenant και ακριβές ενεργό shift ID. Συνεχίζει να αποθηκεύει μόνο την τελευταία θέση. Για συμβατότητα με το υπάρχον SQL CHECK το authenticated session source παραμένει `BROWSER` και για το native APK· δεν χρειάζεται migration. Η θέση είναι διαθέσιμη μόνο στους εξουσιοδοτημένους χρήστες του tenant. Δεν διατηρούνται offline σημεία και δεν γίνεται σιωπηλό restart.

Η νέα έκδοση του backend πρέπει πρώτα να εγκατασταθεί από το ανεξάρτητο CI/NAS release. Το Android workflow δημοσιεύει **artifact**, όχι `latest` GitHub release, ώστε να μη διαταραχθεί ο NAS updater. Δεν είναι απαραίτητο Play Store.

## Υπογραφή για σταθερές αναβαθμίσεις (πριν από πελάτες)

Αν δεν υπάρχουν secrets, κάθε build υπογράφεται με προσωρινό pilot key. Το APK εγκαθίσταται αλλά το επόμενο APK με άλλη υπογραφή **δεν** μπορεί να αναβαθμίσει επί τόπου το παλιό: απαιτείται απεγκατάσταση/επανεγκατάσταση. Για κανονική διάθεση δημιούργησε και κράτησε μόνιμο signing key ιδιωτικά (backup offline). Με Java keytool τοπικά:

```bash
keytool -genkeypair -v -keystore trexantiri-release.p12 -storetype PKCS12 -keyalg RSA -keysize 3072 -validity 10000 -alias trexantiri
```

GitHub Settings → Secrets and variables → Actions → New repository secret:

- `TREXANTIRI_ANDROID_KEYSTORE_B64`: base64 του αρχείου (χωρίς αλλαγές γραμμών)
- `TREXANTIRI_ANDROID_STORE_PASSWORD`: κωδικός keystore
- `TREXANTIRI_ANDROID_KEY_ALIAS`: `trexantiri`
- `TREXANTIRI_ANDROID_KEY_PASSWORD`: κωδικός κλειδιού (ίδιος με keystore για PKCS12)

Μην στέλνεις τα secrets σε chat ή commit. Εκτέλεσε χειροκίνητα **Android Driver APK (direct install)** από Actions. Κράτησε το ίδιο key για κάθε μελλοντική έκδοση. Το workflow δημιουργεί release (non-debuggable) APK και επιβεβαιώνει την υπογραφή. Δεν χρησιμοποιεί το Play Store ούτε δημοσιεύει τον κωδικό υπογραφής.

## Acceptance test πριν από πραγματικούς πελάτες

Χρειάζεται δοκιμή σε πραγματικό Android 8–15+ και διαφορετικούς κατασκευαστές: κλειδωμένη οθόνη 15–30 λεπτά, Google Maps, κινητά δεδομένα, νέα ανάθεση, απώλεια δικτύου/άδεια GPS, λήξη βάρδιας από κέντρο, logout, force-stop, δύο διαφορετικά κέντρα. Επιβεβαίωσε ότι δεν εμφανίζεται θέση εκτός βάρδιας, ότι stale GPS σημειώνεται σωστά και ότι υπάρχει σαφής ενημέρωση των εργαζομένων. Δεν υποστηρίζει iOS APK. Για iPhone χρειάζεται διαφορετική διανομή/υπογραφή iOS.
