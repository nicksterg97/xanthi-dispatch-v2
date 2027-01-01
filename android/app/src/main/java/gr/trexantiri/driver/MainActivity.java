package gr.trexantiri.driver;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.app.NotificationManager;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.view.View;
import android.view.WindowInsets;
import android.webkit.CookieManager;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;
import androidx.webkit.WebViewCompat;
import androidx.webkit.WebViewFeature;
import org.json.JSONObject;
import java.net.URI;
import java.util.Collections;
import java.util.Locale;

/** Loads only the explicitly configured HTTPS origin. No broad JavaScript interface. */
public final class MainActivity extends Activity {
    private static final int REQUEST_PERMISSIONS = 17;
    private WebView web;
    private LinearLayout layout;
    private String origin;
    private boolean resumed, asking;
    private JSONObject pendingStart;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        WebView.setWebContentsDebuggingEnabled(false);
        layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        layout.setBackgroundColor(Color.rgb(23,43,53));
        layout.setOnApplyWindowInsetsListener((v, insets) -> {
            if (Build.VERSION.SDK_INT >= 30) {
                android.graphics.Insets bars = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
                v.setPadding(bars.left,bars.top,bars.right,bars.bottom);
            }
            return insets;
        });
        setContentView(layout);
        layout.requestApplyInsets();
        LinearLayout header = new LinearLayout(this);
        header.setGravity(android.view.Gravity.CENTER_VERTICAL);
        header.setPadding(dp(16),dp(4),dp(8),dp(4));
        TextView title = new TextView(this);
        title.setText("Trexantiri Driver"); title.setTextColor(Color.WHITE); title.setTextSize(17);
        header.addView(title,new LinearLayout.LayoutParams(0,-2,1));
        Button config = new Button(this); config.setText("Σύνδεση"); config.setOnClickListener(v -> configure());
        header.addView(config); layout.addView(header);
        origin = normalizeOrigin(getPreferences(MODE_PRIVATE).getString("origin", ""));
        if (origin == null) configure(); else load();
    }
    private int dp(int n) { return Math.round(n*getResources().getDisplayMetrics().density); }
    static String normalizeOrigin(String value) {
        try {
            if (value == null) return null;
            URI u = new URI(value.trim());
            if (!"https".equalsIgnoreCase(u.getScheme()) || u.getHost()==null || u.getRawUserInfo()!=null || u.getRawQuery()!=null || u.getRawFragment()!=null || (u.getRawPath()!=null&&!u.getRawPath().isEmpty()&&!u.getRawPath().equals("/"))) return null;
            int port=u.getPort(); if (port==0 || port>65535) return null;
            String host=u.getHost().toLowerCase(Locale.ROOT);
            return "https://"+host+(port==-1||port==443?"":":"+port);
        } catch(Exception e) { return null; }
    }
    private boolean sameOrigin(Uri url) {
        if (url==null || url.getHost()==null || url.getUserInfo()!=null) return false;
        String candidate=normalizeOrigin(url.getScheme()+"://"+url.getHost()+(url.getPort()==-1?"":":"+url.getPort()));
        return origin!=null && origin.equals(candidate);
    }
    private void configure() {
        EditText url = new EditText(this);
        url.setSingleLine(true); url.setInputType(android.text.InputType.TYPE_CLASS_TEXT|android.text.InputType.TYPE_TEXT_VARIATION_URI);
        url.setHint("https://app.example.com"); if(origin!=null)url.setText(origin);
        AlertDialog dialog=new AlertDialog.Builder(this).setTitle("Διεύθυνση Trexantiri").setMessage("Βάλτε το HTTPS URL που σας έδωσε η εταιρεία σας. Χρησιμοποιήστε μόνο τη γνωστή, επίσημη διεύθυνσή της.").setView(url).setNegativeButton("Ακύρωση",null).setPositiveButton("Σύνδεση",null).create();
        dialog.setOnShowListener(x -> dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v -> {
            String next=normalizeOrigin(url.getText().toString());
            if(next==null){url.setError("Έγκυρη διεύθυνση HTTPS χωρίς υποδιαδρομή");return;}
            dialog.dismiss();
            if(!next.equals(origin)){
                stopTracking(); pendingStart=null; origin=next;
                getPreferences(MODE_PRIVATE).edit().putString("origin",origin).apply();
                if(web!=null){layout.removeView(web);web.destroy();web=null;}
                CookieManager.getInstance().removeAllCookies(ignored -> {CookieManager.getInstance().flush();load();});
            } else if(web==null)load(); else web.reload();
        }));
        dialog.show();
    }
    private void load() {
        if(origin==null||isFinishing()||isDestroyed())return;
        if(!WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER)){
            new AlertDialog.Builder(this).setTitle("Απαιτείται ενημέρωση").setMessage("Ενημερώστε το Android System WebView ή το Chrome και ανοίξτε ξανά την εφαρμογή.").setPositiveButton("OK",null).show();return;
        }
        web=new WebView(this); web.setBackgroundColor(Color.WHITE);
        WebSettings s=web.getSettings(); s.setJavaScriptEnabled(true);s.setDomStorageEnabled(true);s.setAllowFileAccess(false);s.setAllowContentAccess(false);s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);s.setSupportMultipleWindows(false);s.setGeolocationEnabled(false);
        CookieManager.getInstance().setAcceptCookie(true);CookieManager.getInstance().setAcceptThirdPartyCookies(web,false);
        web.setWebViewClient(new WebViewClient(){
            @Override public boolean shouldOverrideUrlLoading(WebView w,WebResourceRequest request){
                Uri uri=request.getUrl(); if(sameOrigin(uri))return false;
                if(request.isForMainFrame()&&( "https".equals(uri.getScheme())||"tel".equals(uri.getScheme()))){
                    try{startActivity(new Intent(Intent.ACTION_VIEW,uri));}catch(Exception e){toast("Δεν βρέθηκε εφαρμογή για τον σύνδεσμο.");}
                }return true;
            }
            @Override public void onReceivedSslError(WebView w,android.webkit.SslErrorHandler h,android.net.http.SslError e){h.cancel();stopTracking();toast("Μη έγκυρο πιστοποιητικό HTTPS.");}
        });
        WebViewCompat.addWebMessageListener(web,"TrexantiriNative",Collections.singleton(origin),(view,message,source,isMain,reply)->{
            if(!isMain||!sameOrigin(source)||view!=web)return;
            try {
                JSONObject cmd=new JSONObject(message.getData());
                String action=cmd.optString("action");
                if("stop".equals(action)){pendingStart=null;stopTracking();}
                else if("start".equals(action)&&resumed)requestTracking(cmd);
                JSONObject response=new JSONObject().put("running",TrackingService.running).put("status",TrackingService.status);
                reply.postMessage(response.toString());
            }catch(Exception e){toast("Μη έγκυρη εντολή GPS.");}
        });
        layout.addView(web,new LinearLayout.LayoutParams(-1,0,1));web.loadUrl(origin+"/");
    }
    private void requestTracking(JSONObject cmd) {
        if(TrackingService.running||asking||pendingStart!=null)return;
        if(cmd.optLong("shift_id",0)<=0||cmd.optString("csrf").length()<20)return;
        asking=true;
        AlertDialog confirm=new AlertDialog.Builder(this).setTitle("GPS κατά τη βάρδια")
            .setMessage("Η τοποθεσία σας αποστέλλεται στο κέντρο κάθε περίπου 15 δευτερόλεπτα όσο διαρκεί η βάρδια, ακόμη και με κλειδωμένη οθόνη. Μπορείτε να σταματήσετε το GPS από την ειδοποίηση ή τη λήξη βάρδιας. Απαιτείται ακριβής τοποθεσία και ειδοποιήσεις.")
            .setNegativeButton("Όχι τώρα",(d,w)->asking=false).setPositiveButton("Ενεργοποίηση",(d,w)->{asking=false;pendingStart=cmd;permissions();}).create();
        confirm.setOnCancelListener(d->asking=false);confirm.show();
    }
    private boolean granted(String p){return checkSelfPermission(p)==PackageManager.PERMISSION_GRANTED;}
    private void permissions(){
        java.util.ArrayList<String> missing=new java.util.ArrayList<>();
        if(!granted(Manifest.permission.ACCESS_FINE_LOCATION)){missing.add(Manifest.permission.ACCESS_FINE_LOCATION);missing.add(Manifest.permission.ACCESS_COARSE_LOCATION);}
        if(Build.VERSION.SDK_INT>=33&&!granted(Manifest.permission.POST_NOTIFICATIONS))missing.add(Manifest.permission.POST_NOTIFICATIONS);
        if(!missing.isEmpty()){asking=true;requestPermissions(missing.toArray(new String[0]),REQUEST_PERMISSIONS);}else launchTracking();
    }
    @Override public void onRequestPermissionsResult(int code,String[] p,int[] results){super.onRequestPermissionsResult(code,p,results);if(code==REQUEST_PERMISSIONS){asking=false;if(resumed)launchTracking();}}
    private void launchTracking(){
        JSONObject cmd=pendingStart;pendingStart=null;if(cmd==null||!resumed)return;
        if(!granted(Manifest.permission.ACCESS_FINE_LOCATION)||(Build.VERSION.SDK_INT>=33&&!granted(Manifest.permission.POST_NOTIFICATIONS))||!getSystemService(NotificationManager.class).areNotificationsEnabled()) {toast("Απαιτείται ακριβής τοποθεσία και ενεργές ειδοποιήσεις. Ενεργοποιήστε τις από τις ρυθμίσεις Android.");return;}
        String cookie=CookieManager.getInstance().getCookie(origin+"/");String sid=null;
        if(cookie!=null)for(String part:cookie.split(";")){String t=part.trim();if(t.startsWith("sid=")){sid=t;break;}}
        if(sid==null){toast("Συνδεθείτε ξανά στο Trexantiri.");return;}
        Intent i=new Intent(this,TrackingService.class).putExtra("origin",origin).putExtra("cookie",sid).putExtra("csrf",cmd.optString("csrf")).putExtra("shift",cmd.optLong("shift_id"));
        try{startForegroundService(i);}catch(Exception e){toast("Το GPS δεν ξεκίνησε. Δοκιμάστε ξανά με ανοικτή εφαρμογή.");}
    }
    private void stopTracking(){stopService(new Intent(this,TrackingService.class));}
    private void toast(String message){Toast.makeText(this,message,Toast.LENGTH_LONG).show();}
    @Override protected void onResume(){super.onResume();resumed=true;if(pendingStart!=null&&!asking)launchTracking();}
    @Override protected void onPause(){resumed=false;super.onPause();}
    @Override protected void onDestroy(){if(web!=null){web.destroy();web=null;}super.onDestroy();}
    @Override public void onBackPressed(){if(web!=null&&web.canGoBack())web.goBack();else super.onBackPressed();}
}
