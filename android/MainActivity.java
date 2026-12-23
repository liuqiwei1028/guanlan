package cn.guanlan.research;

import android.Manifest;
import android.app.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.*;
import android.provider.Settings;
import android.webkit.*;
import android.widget.*;
import java.io.*;
import java.util.*;
import java.util.concurrent.*;
import java.nio.charset.StandardCharsets;
import com.chaquo.python.Python;
import com.chaquo.python.PyObject;
import com.chaquo.python.android.AndroidPlatform;

public final class MainActivity extends Activity {
    private static final String HOST="appassets.androidplatform.net";
    private static final String START="https://"+HOST+"/static/index.html";
    private static final String CHANNEL="markets";
    private static final int OPEN=71,SAVE=72,PERMISSION=73;
    private static final ExecutorService workers=Executors.newFixedThreadPool(9);
    private static PyObject engine;
    private WebView web;
    private ValueCallback<Uri[]> upload;
    private byte[] pendingSave;
    private boolean alive=true;
    private NotificationManager alerts;
    private AppUpdate updates;
    private final Map<Integer,String> replies=new ConcurrentHashMap<>();
    private int count;
    private final java.util.concurrent.atomic.AtomicReference<String> pendingNotice =
        new java.util.concurrent.atomic.AtomicReference<>();
    private void receiveNotice(Intent intent){
        if(intent==null)return;
        String route=intent.getStringExtra("notice");
        intent.removeExtra("notice");
        if(route!=null&&route.matches("(news-[A-Za-z0-9_-]+|world-(nq|kospi)-[0-9]+)")&&route.length()<=128)
            pendingNotice.set(route);
    }
    @Override protected void onNewIntent(Intent intent){
        super.onNewIntent(intent);
        receiveNotice(intent);
        js("window.mobileNotice && window.mobileNotice()");
    }
    private static synchronized void startEngine(Context ctx) throws IOException {
        if(engine!=null)return;
        File home=ctx.getFilesDir(), cache=new File(home,"data/cache");
        if(!cache.isDirectory()&&!cache.mkdirs())throw new IOException();
        for(String name:ctx.getAssets().list("seeds")){
            File dest=new File(cache,name);
            if(!dest.exists())copyAsset(ctx,"seeds/"+name,dest);
        }
        copyAsset(ctx,"chaquopy/cacert.pem",new File(home,"cacert.pem"));
        if(!Python.isStarted())Python.start(new AndroidPlatform(ctx));
        PyObject module=Python.getInstance().getModule("phone");
        module.callAttr("initialize",home.getAbsolutePath());
        engine=module;
    }
    private static void copyAsset(Context ctx,String name,File dest) throws IOException {
        File temp=new File(dest.getPath()+".tmp");
        try(InputStream in=ctx.getAssets().open(name);OutputStream out=new FileOutputStream(temp)){
            byte[] data=new byte[32768];int n;
            while((n=in.read(data))!=-1)out.write(data,0,n);
        }
        if(!temp.renameTo(dest))throw new IOException("本地数据初始化失败");
    }
    @Override public void onCreate(Bundle state){
        super.onCreate(state);
        receiveNotice(getIntent());
        updates=new AppUpdate(this);
        alerts=getSystemService(NotificationManager.class);
        if(Build.VERSION.SDK_INT>=26){
            alerts.createNotificationChannel(new NotificationChannel(CHANNEL,"重大快讯和行情异动",NotificationManager.IMPORTANCE_DEFAULT));
        }
        LinearLayout splash=new LinearLayout(this);
        splash.setGravity(android.view.Gravity.CENTER);
        splash.setOrientation(LinearLayout.VERTICAL);
        ImageView logo=new ImageView(this);
        logo.setImageResource(R.drawable.logo);
        splash.addView(logo);
        TextView text=new TextView(this);
        text.setTextSize(18);
        text.setGravity(android.view.Gravity.CENTER);
        text.setTextColor(0xff162b50);
        text.setText("\n观澜投研\n\n正在加载行情与本地数据…");
        splash.addView(text);
        setContentView(splash);
        workers.execute(()->{
            try{
                startEngine(getApplicationContext());
                runOnUiThread(()->{if(alive)showApp();});
            }catch(Throwable t){
                android.util.Log.e("Guanlan","Engine initialization",t);
                runOnUiThread(()->{
                    if(!alive)return;
                    text.setText("未能启动本地引擎\n"+t.getClass().getSimpleName()+"\n请检查可用空间，点此重试");
                    text.setOnClickListener(v->recreate());
                });
            }
        });
    }
    private void showApp(){
        web=new WebView(this);
        WebSettings s=web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        s.setJavaScriptCanOpenWindowsAutomatically(false);
        s.setTextZoom(100);
        web.setBackgroundColor(0xfff2f5fb);
        web.addJavascriptInterface(new Phone(),"Guanlan");
        web.setWebViewClient(new WebViewClient(){
            @Override public boolean shouldOverrideUrlLoading(WebView w,WebResourceRequest req){
                Uri u=req.getUrl();
                if(START.equals(u.buildUpon().fragment(null).build().toString()))return false;
                if(req.isForMainFrame() && req.hasGesture())external(u);
                return true;
            }
            @Override public WebResourceResponse shouldInterceptRequest(WebView w,WebResourceRequest req){
                Uri u=req.getUrl();
                String path=u.getPath();
                if("https".equals(u.getScheme())&&HOST.equals(u.getAuthority())&&path!=null&&
                        path.matches("/static/[a-zA-Z0-9_-]+[.](js|css|svg|html)")){
                    String mime=path.endsWith(".js")?"application/javascript":path.endsWith(".css")?"text/css":
                                path.endsWith(".svg")?"image/svg+xml":"text/html";
                    try{
                        Map<String,String> headers=new HashMap<>();
                        headers.put("Content-Security-Policy","default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'");
                        headers.put("Cache-Control","no-store");
                        return new WebResourceResponse(mime,"UTF-8",200,"OK",headers,getAssets().open(path.substring(1)));
                    }catch(IOException ignored){}
                }
                return new WebResourceResponse("text/plain","UTF-8",403,"Forbidden",Collections.emptyMap(),new ByteArrayInputStream(new byte[0]));
            }
        });
        web.setWebChromeClient(new WebChromeClient(){
            @Override public boolean onShowFileChooser(WebView w,ValueCallback<Uri[]> cb,FileChooserParams p){
                if(upload!=null)upload.onReceiveValue(null);
                upload=cb;
                try{
                    startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                        .setType("*/*").putExtra(Intent.EXTRA_MIME_TYPES,new String[]{"text/*","application/csv","application/vnd.ms-excel","application/octet-stream"}),OPEN);
                }catch(ActivityNotFoundException e){upload=null;cb.onReceiveValue(null);message("未找到系统文件选择器");}
                return true;
            }
        });
        setContentView(web);
        web.loadUrl(START);
    }
    private void external(Uri u){
        if(("https".equals(u.getScheme())||"http".equals(u.getScheme()))&&u.getHost()!=null&&!HOST.equals(u.getHost())){
            try{startActivity(new Intent(Intent.ACTION_VIEW,u).addCategory(Intent.CATEGORY_BROWSABLE));}
            catch(ActivityNotFoundException e){message("未找到浏览器");}
        }
    }
    private void message(String m){
        runOnUiThread(()->{if(alive)Toast.makeText(this,m,Toast.LENGTH_SHORT).show();});
    }
    private void js(String cmd){
        runOnUiThread(()->{if(alive && web!=null)web.evaluateJavascript(cmd,null);});
    }
    public final class Phone {
        @JavascriptInterface public void query(int id,String path,String body){
            if(id<0||path==null||path.length()>512||(body!=null&&body.length()>1048576)){
                js("mobileDone("+id+",false)");return;
            }
            workers.execute(()->{
                try{
                    String value=engine.callAttr("call",path,body).toString();
                    replies.put(id,value);
                    js("mobileDone("+id+",true)");
                }catch(Throwable e){js("mobileDone("+id+",false)");}
            });
        }
        @JavascriptInterface public String take(int id){return replies.remove(id);}
        @JavascriptInterface public String appVersion(){return updates.version();}
        @JavascriptInterface public void checkUpdates(){
            runOnUiThread(()->{if(alive)updates.check(true);});
        }
        @JavascriptInterface public boolean canNotify(){
            if(Build.VERSION.SDK_INT>=33&&checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)!=PackageManager.PERMISSION_GRANTED)return false;
            return alerts.areNotificationsEnabled() && (Build.VERSION.SDK_INT<26 || alerts.getNotificationChannel(CHANNEL).getImportance()!=NotificationManager.IMPORTANCE_NONE);
        }
        @JavascriptInterface public void askNotify(){
            runOnUiThread(()->{
                if(Build.VERSION.SDK_INT>=33&&checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)!=PackageManager.PERMISSION_GRANTED)
                    requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS},PERMISSION);
                else startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,Uri.parse("package:"+getPackageName())));
            });
        }
        @JavascriptInterface public String takeNotice(){return pendingNotice.getAndSet(null);}
        @JavascriptInterface public void notifyMarket(String msg,String route){
            if(!canNotify()||msg==null||route==null)return;
            int slot=++count%8;
            PendingIntent tap=PendingIntent.getActivity(MainActivity.this,slot,
                new Intent(MainActivity.this,MainActivity.class).putExtra("notice",route)
                    .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP|Intent.FLAG_ACTIVITY_CLEAR_TOP),
                PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);
            Notification.Builder b=Build.VERSION.SDK_INT>=26?new Notification.Builder(MainActivity.this,CHANNEL):new Notification.Builder(MainActivity.this);
            alerts.notify(slot,b.setContentTitle("观澜投研").setContentText(msg).setStyle(new Notification.BigTextStyle().bigText(msg))
                .setSmallIcon(R.drawable.status).setContentIntent(tap).setAutoCancel(true).build());
        }
        @JavascriptInterface public void saveFile(String name,String text){
            if(name==null||text==null||name.contains("/")||name.contains("\\")||!name.matches(".+[.](csv|txt)")||text.length()>4000000)return;
            runOnUiThread(()->{
                if(!alive||pendingSave!=null)return;
                pendingSave=text.getBytes(StandardCharsets.UTF_8);
                try{startActivityForResult(new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                    .setType(name.endsWith(".csv")?"text/csv":"text/plain").putExtra(Intent.EXTRA_TITLE,name),SAVE);}
                catch(ActivityNotFoundException e){pendingSave=null;message("未找到系统文件管理器");}
            });
        }
    }
    @Override public void onRequestPermissionsResult(int code,String[] names,int[] results){
        super.onRequestPermissionsResult(code,names,results);
        if(code==PERMISSION)js("mobilePermission("+new Phone().canNotify()+")");
    }
    @Override protected void onActivityResult(int code,int result,Intent intent){
        super.onActivityResult(code,result,intent);
        if(code==AppUpdate.INSTALL_PERMISSION){updates.permissionResult();return;}
        Uri u=result==RESULT_OK&&intent!=null?intent.getData():null;
        if(u!=null&&!"content".equals(u.getScheme()))u=null;
        final Uri file=u;
        if(code==OPEN&&upload!=null){
            ValueCallback<Uri[]> cb=upload;upload=null;
            cb.onReceiveValue(file==null?null:new Uri[]{file});
        }else if(code==SAVE){
            byte[] bytes=pendingSave;pendingSave=null;
            if(file!=null&&bytes!=null)workers.execute(()->{
                try(OutputStream out=getContentResolver().openOutputStream(file,"wt")){
                    if(out==null)throw new IOException();
                    out.write(bytes);out.flush();message("文件已保存");
                }catch(Exception ex){message("保存失败，请更换文件夹");}
            });
        }
    }
    @Override public void onBackPressed(){
        if(web==null){super.onBackPressed();return;}
        web.evaluateJavascript("typeof mobileBack==='function' && mobileBack()",v->{
            if(!"true".equals(v)&&alive)moveTaskToBack(true);
        });
    }
    @Override protected void onPause(){updates.pause();if(web!=null)web.onPause();super.onPause();}
    @Override protected void onResume(){super.onResume();if(web!=null)web.onResume();updates.resume();}
    @Override protected void onDestroy(){
        alive=false;updates.destroy();
        if(upload!=null)upload.onReceiveValue(null);
        if(web!=null){web.removeJavascriptInterface("Guanlan");web.destroy();web=null;}
        replies.clear();super.onDestroy();
    }
}
