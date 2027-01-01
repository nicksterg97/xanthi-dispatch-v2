package gr.trexantiri.driver;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.pm.ServiceInfo;
import android.location.Location;
import android.location.LocationListener;
import android.location.LocationManager;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.SystemClock;
import org.json.JSONArray;
import org.json.JSONObject;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.HashSet;
import java.util.Set;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;
import javax.net.ssl.HttpsURLConnection;

/** A user-started, shift-bound location FGS. No restart on boot or after force stop. */
public final class TrackingService extends Service implements LocationListener {
    private static final String STOP="gr.trexantiri.driver.STOP";
    private static final String TRACK="tracking", ORDERS="orders";
    private static final int NOTICE=101, ORDER_NOTICE=102;
    public static volatile boolean running=false;
    public static volatile String status="GPS παρασκηνίου ανενεργό";
    private volatile boolean active=false, listening=false;
    private volatile Location latest;
    private volatile HttpsURLConnection inFlight;
    private ScheduledExecutorService executor;
    private final Handler ui=new Handler(Looper.getMainLooper());
    private LocationManager locations;
    private String origin,cookie,csrf;
    private long shift,lastAuthorized,lastSentFix;
    private final Set<Long> knownOrders=new HashSet<>();
    @Override public IBinder onBind(Intent intent){return null;}
    @Override public int onStartCommand(Intent intent,int flags,int startId){
        if(intent==null||STOP.equals(intent.getAction())){end("GPS παρασκηνίου ανενεργό");return START_NOT_STICKY;}
        if(active)return START_NOT_STICKY;
        origin=MainActivity.normalizeOrigin(intent.getStringExtra("origin"));cookie=intent.getStringExtra("cookie");csrf=intent.getStringExtra("csrf");shift=intent.getLongExtra("shift",0);
        if(origin==null||cookie==null||!cookie.startsWith("sid=")||csrf==null||shift<=0||checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION)!=PackageManager.PERMISSION_GRANTED){end("GPS: απαιτείται σύνδεση και άδεια");return START_NOT_STICKY;}
        NotificationManager nm=getSystemService(NotificationManager.class);
        nm.createNotificationChannel(new NotificationChannel(TRACK,"GPS βάρδιας",NotificationManager.IMPORTANCE_LOW));
        nm.createNotificationChannel(new NotificationChannel(ORDERS,"Νέες αναθέσεις",NotificationManager.IMPORTANCE_HIGH));
        if(!nm.areNotificationsEnabled()||nm.getNotificationChannel(TRACK).getImportance()==NotificationManager.IMPORTANCE_NONE){end("Ενεργοποιήστε τις ειδοποιήσεις GPS");return START_NOT_STICKY;}
        try{
            Notification n=notification("Έλεγχος ενεργής βάρδιας…");
            if(Build.VERSION.SDK_INT>=29)startForeground(NOTICE,n,ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION);else startForeground(NOTICE,n);
        }catch(Exception e){end("Αδυναμία εκκίνησης GPS");return START_NOT_STICKY;}
        active=true;running=true;status="Έλεγχος ενεργής βάρδιας…";lastAuthorized=SystemClock.elapsedRealtime();
        locations=getSystemService(LocationManager.class);
        executor=Executors.newSingleThreadScheduledExecutor();executor.scheduleWithFixedDelay(this::tick,0,15,TimeUnit.SECONDS);
        return START_NOT_STICKY;
    }
    private PendingIntent open(){return PendingIntent.getActivity(this,0,new Intent(this,MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP|Intent.FLAG_ACTIVITY_CLEAR_TOP),PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);}
    private Notification notification(String body){
        PendingIntent stop=PendingIntent.getService(this,1,new Intent(this,TrackingService.class).setAction(STOP),PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);
        return new Notification.Builder(this,TRACK).setSmallIcon(R.drawable.ic_location).setContentTitle("Trexantiri · GPS βάρδιας").setContentText(body).setContentIntent(open()).setOngoing(true).setOnlyAlertOnce(true).addAction(new Notification.Action.Builder(null,"Διακοπή GPS",stop).build()).build();
    }
    @SuppressLint("MissingPermission") // tracked explicitly at service start and every tick
    private void update(String value){if(!active)return;status=value;getSystemService(NotificationManager.class).notify(NOTICE,notification(value));}
    private void startListeners(){
        if(!active||listening)return;
        if(checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION)!=PackageManager.PERMISSION_GRANTED){end("Η άδεια GPS ανακλήθηκε");return;}
        boolean registered=false;
        for(String provider:new String[]{LocationManager.GPS_PROVIDER,LocationManager.NETWORK_PROVIDER})try{
            if(locations.isProviderEnabled(provider)){locations.requestLocationUpdates(provider,5000L,0f,this,Looper.getMainLooper());registered=true;}
        }catch(IllegalArgumentException|SecurityException ignored){}
        listening=registered;
        if(!registered)update("Ενεργοποιήστε την τοποθεσία Android");
    }
    @Override public void onLocationChanged(Location l){
        if(!active||!listening||l==null||!l.hasAccuracy())return;
        Location old=latest;
        if(old==null||l.getElapsedRealtimeNanos()-old.getElapsedRealtimeNanos()>TimeUnit.SECONDS.toNanos(15)||l.getAccuracy()<=old.getAccuracy()+15)latest=new Location(l);
    }
    @Override public void onProviderDisabled(String provider){if(active){latest=null;update("Ένας πάροχος GPS απενεργοποιήθηκε");}}
    @Override public void onProviderEnabled(String provider){if(active&&!listening)startListeners();}
    @Override public void onStatusChanged(String provider,int status,android.os.Bundle extras){}
    @SuppressLint("MissingPermission") // permission checked before the HTTP request / notifications
    private void tick(){
        if(!active)return;
        if(checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION)!=PackageManager.PERMISSION_GRANTED||(Build.VERSION.SDK_INT>=33&&checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)!=PackageManager.PERMISSION_GRANTED)||!getSystemService(NotificationManager.class).areNotificationsEnabled()||getSystemService(NotificationManager.class).getNotificationChannel(TRACK).getImportance()==NotificationManager.IMPORTANCE_NONE){end("GPS σταμάτησε: αλλαγή δικαιωμάτων");return;}
        HttpsURLConnection conn=null;
        try{
            JSONObject body=new JSONObject().put("shift_id",shift);
            Location l=latest;long fix=0;
            if(l!=null&&l.getElapsedRealtimeNanos()>lastSentFix&&SystemClock.elapsedRealtimeNanos()-l.getElapsedRealtimeNanos()<=TimeUnit.SECONDS.toNanos(45)){
                fix=l.getElapsedRealtimeNanos();body.put("lat",l.getLatitude()).put("lon",l.getLongitude()).put("accuracy",l.getAccuracy()).put("timestamp",l.getTime());
            }
            conn=(HttpsURLConnection)new URL(origin+"/api/driver/background").openConnection();inFlight=conn;
            conn.setInstanceFollowRedirects(false);conn.setConnectTimeout(6000);conn.setReadTimeout(6000);conn.setRequestMethod("POST");conn.setDoOutput(true);conn.setRequestProperty("Cookie",cookie);conn.setRequestProperty("X-CSRF-Token",csrf);conn.setRequestProperty("Content-Type","application/json");conn.setRequestProperty("Accept","application/json");
            byte[] data=body.toString().getBytes(StandardCharsets.UTF_8);conn.setFixedLengthStreamingMode(data.length);
            if(!active)return;
            try(java.io.OutputStream out=conn.getOutputStream()){out.write(data);}
            int code=conn.getResponseCode();if(!active)return;
            if(code==401||code==403||code==409||code==428){end("Η βάρδια ή η σύνδεση έληξε");return;}
            if(code==404){end("Απαιτείται ενημέρωση Trexantiri στον server");return;}
            if(code!=200)throw new IllegalStateException("HTTP status");
            JSONObject result;
            try(InputStream in=conn.getInputStream();ByteArrayOutputStream out=new ByteArrayOutputStream()){
                byte[] buf=new byte[2048];int n;while((n=in.read(buf))!=-1){if(out.size()+n>32000)throw new IllegalStateException("Response too large");out.write(buf,0,n);}result=new JSONObject(out.toString("UTF-8"));
            }
            if(!result.optBoolean("active",false)){end("Η βάρδια έληξε");return;}
            if(!active)return;lastAuthorized=SystemClock.elapsedRealtime();if(fix!=0)lastSentFix=fix;
            ui.post(()->{if(active)startListeners();});
            String state=result.optBoolean("stored")?"GPS ενεργό · το στίγμα εστάλη":(listening?"GPS ενεργό · αναμονή νέου στίγματος":"Αναμονή σήματος GPS");
            update(state);
            JSONArray assigned=result.optJSONArray("assigned");Set<Long> next=new HashSet<>();
            if(assigned!=null)for(int j=0;j<assigned.length();j++){long id=assigned.optLong(j,0);if(id>0)next.add(id);}
            boolean newOrder=false;for(long id:next)if(!knownOrders.contains(id))newOrder=true;
            knownOrders.clear();knownOrders.addAll(next);
            if(newOrder&&active){Notification notice=new Notification.Builder(this,ORDERS).setSmallIcon(R.drawable.ic_location).setContentTitle("Νέα ανάθεση Trexantiri").setContentText("Ανοίξτε την εφαρμογή όταν είστε σταματημένοι.").setAutoCancel(true).setContentIntent(open()).build();getSystemService(NotificationManager.class).notify(ORDER_NOTICE,notice);}
        }catch(Exception e){
            if(!active)return;
            if(SystemClock.elapsedRealtime()-lastAuthorized>90000L)end("GPS σταμάτησε: δεν υπάρχει σύνδεση με το κέντρο");
            else update("Προσωρινή απώλεια σύνδεσης · νέα προσπάθεια");
        }finally{if(conn!=null)conn.disconnect();inFlight=null;}
    }
    private void end(String message){status=message;active=false;running=false;ui.post(()->{if(!active){stopForeground(STOP_FOREGROUND_REMOVE);stopSelf();}});}
    @Override public void onDestroy(){
        if(active)status="GPS παρασκηνίου ανενεργό";active=false;running=false;if(executor!=null)executor.shutdownNow();HttpsURLConnection c=inFlight;if(c!=null)c.disconnect();
        if(locations!=null)try{locations.removeUpdates(this);}catch(SecurityException ignored){}
        latest=null;cookie=null;csrf=null;stopForeground(STOP_FOREGROUND_REMOVE);super.onDestroy();
    }
}
