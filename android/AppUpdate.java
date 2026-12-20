package cn.guanlan.research;

import android.app.*;
import android.content.*;
import android.content.pm.*;
import android.net.Uri;
import android.os.*;
import android.provider.Settings;
import android.widget.Toast;
import java.io.*;
import java.net.HttpURLConnection;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.util.*;
import java.util.concurrent.*;
import org.json.JSONObject;

final class AppUpdate {
    static final int INSTALL_PERMISSION=74;
    private static final ExecutorService worker=Executors.newSingleThreadExecutor();
    private final Activity owner;
    private final SharedPreferences prefs;
    private final PackageInfo installed;
    private long lastCheck;
    private boolean foreground, checking, manual, permissionPending;
    private volatile boolean destroyed,cancelled;
    private Runnable pending;
    private AlertDialog dialog;
    private ProgressDialog progress;
    private UpdateRelease ready;

    AppUpdate(Activity owner){
        this.owner=owner;
        prefs=owner.getSharedPreferences("updates",Context.MODE_PRIVATE);
        try{
            installed=owner.getPackageManager().getPackageInfo(owner.getPackageName(),signatureFlags());
        }catch(PackageManager.NameNotFoundException e){throw new IllegalStateException(e);}
    }

    private static int signatureFlags(){
        return Build.VERSION.SDK_INT>=28?PackageManager.GET_SIGNING_CERTIFICATES:PackageManager.GET_SIGNATURES;
    }
    private static Signature[] signers(PackageInfo p){
        return Build.VERSION.SDK_INT>=28?p.signingInfo.getApkContentsSigners():p.signatures;
    }
    private static long code(PackageInfo p){
        return Build.VERSION.SDK_INT>=28?p.getLongVersionCode():p.versionCode;
    }
    String version(){return installed.versionName;}

    void resume(){
        foreground=true;
        if(pending!=null){
            Runnable next=pending;pending=null;next.run();
        }else if(lastCheck==0||SystemClock.elapsedRealtime()-lastCheck>=6*3600000L)check(false);
    }
    void pause(){foreground=false;}
    void destroy(){
        destroyed=true;pending=null;
        if(dialog!=null)dialog.dismiss();
        if(progress!=null)progress.dismiss();
    }
    private void present(Runnable action){
        owner.runOnUiThread(()->{
            if(destroyed||owner.isFinishing())return;
            if(foreground)action.run();else pending=action;
        });
    }
    private void toast(String s){Toast.makeText(owner,s,Toast.LENGTH_SHORT).show();}

    private UpdateRelease latest()throws Exception{
        String pkg=owner.getPackageName();
        String path=pkg.endsWith(".preview")?"android/latest.json":"android/release.json";
        HttpURLConnection c=UpdateRelease.open(UpdateRelease.ORIGIN+path);
        try(InputStream in=c.getInputStream()){
            ByteArrayOutputStream bytes=new ByteArrayOutputStream();
            byte[] block=new byte[2048];int n;
            while((n=in.read(block))!=-1){
                if(bytes.size()+n>16384)throw new IOException();
                bytes.write(block,0,n);
            }
            JSONObject j=new JSONObject(new String(bytes.toByteArray(),StandardCharsets.UTF_8));
            return new UpdateRelease(pkg,j.getString("package"),j.getInt("versionCode"),
                j.getString("versionName"),j.getLong("size"),j.getString("sha256"),j.optString("notes",""));
        }finally{c.disconnect();}
    }
    void check(boolean requested){
        if(destroyed||progress!=null||permissionPending||(dialog!=null&&dialog.isShowing()))return;
        if(requested){manual=true;toast("正在检查更新…");}
        if(checking)return;
        checking=true;
        lastCheck=SystemClock.elapsedRealtime();
        worker.execute(()->{
            try{
                UpdateRelease r=latest();
                if(r.code<=code(installed))UpdateProvider.file(owner).delete();
                present(()->{
                    boolean explicit=manual;
                    manual=false;checking=false;
                    if(r.shouldPrompt(code(installed),explicit,prefs.getInt("laterCode",0),
                            prefs.getLong("laterUntil",0),System.currentTimeMillis())){
                        offer(r);
                    }else if(explicit)toast("已是最新版本 "+version());
                });
            }catch(Exception e){
                present(()->{
                    checking=false;
                    if(manual)toast("暂时无法检查更新，请稍后重试");
                    manual=false;
                });
            }
        });
    }
    private void offer(UpdateRelease r){
        String message=String.format(Locale.CHINA,"当前版本 %s  ·  下载大小 %.1f MB\n\n%s\n\n下载完成后，请在系统界面确认安装。",
                version(),r.bytes/1048576.0,r.notes);
        Runnable later=()->prefs.edit().putInt("laterCode",r.code)
                .putLong("laterUntil",System.currentTimeMillis()+86400000L).apply();
        dialog=new AlertDialog.Builder(owner).setTitle("观澜投研 "+r.name+" 可更新")
                .setMessage(message)
                .setNegativeButton("明天提醒",(d,i)->later.run())
                .setOnCancelListener(d->later.run())
                .setPositiveButton("立即更新",(d,i)->download(r)).show();
    }

    private void download(UpdateRelease r){
        cancelled=false;
        progress=new ProgressDialog(owner);
        progress.setProgressStyle(ProgressDialog.STYLE_HORIZONTAL);
        progress.setTitle("更新观澜投研 "+r.name);
        progress.setMessage("正在下载，请保持网络连接");
        progress.setMax(100);
        progress.setCanceledOnTouchOutside(false);
        progress.setOnCancelListener(d->cancelled=true);
        progress.setButton(DialogInterface.BUTTON_NEGATIVE,"取消",(d,i)->cancelled=true);
        progress.show();
        worker.execute(()->{
            String failure=null;
            File tmp=new File(owner.getCacheDir(),"update-part.apk");
            File apk=UpdateProvider.file(owner);
            try{
                if(apk.length()!=r.bytes || !cached(apk,r)){
                    apk.delete();
                    HttpURLConnection c=UpdateRelease.open(r.url);
                    try(InputStream in=c.getInputStream();OutputStream out=new FileOutputStream(tmp)){
                        r.copyVerified(in,out,()->destroyed||cancelled,value->owner.runOnUiThread(()->{
                            if(progress!=null&&!destroyed){
                                progress.setProgress(value);
                                if(value==100)progress.setMessage("正在校验安装包…");
                            }
                        }));
                    }finally{c.disconnect();}
                    if(!tmp.renameTo(apk))throw new IOException();
                }
                PackageInfo candidate=owner.getPackageManager().getPackageArchiveInfo(apk.getPath(),signatureFlags());
                if(candidate==null||!installed.packageName.equals(candidate.packageName)
                        ||code(candidate)!=r.code||code(candidate)<=code(installed)
                        ||!r.name.equals(candidate.versionName)||signers(installed)==null||signers(installed).length==0
                        ||!Arrays.equals(signers(installed),signers(candidate))){
                    apk.delete();
                    throw new GeneralSecurityException();
                }
            }catch(GeneralSecurityException e){
                failure="安装包校验失败，已停止安装。请稍后重试。";
            }catch(Exception e){
                failure="下载未完成，请检查网络和可用空间后重试。";
            }finally{tmp.delete();}
            final String error=failure;
            present(()->{
                progress.dismiss();progress=null;
                if(cancelled)return;
                if(error!=null){
                    dialog=new AlertDialog.Builder(owner).setTitle("暂时无法更新").setMessage(error)
                        .setPositiveButton("重试",(d,i)->download(r)).setNegativeButton("取消",null).show();
                }else{
                    ready=r;
                    install();
                }
            });
        });
    }
    private boolean cached(File apk,UpdateRelease r){
        try(InputStream in=new FileInputStream(apk)){
            r.copyVerified(in,new OutputStream(){
                public void write(int b){}
                public void write(byte[] b,int off,int n){}
            },()->destroyed||cancelled,value->{});
            return true;
        }catch(Exception ex){return false;}
    }
    private boolean allowed(){
        return Build.VERSION.SDK_INT<26||owner.getPackageManager().canRequestPackageInstalls();
    }
    void permissionResult(){
        permissionPending=false;
        if(ready==null)return;
        present(()->{
            if(allowed())install();
            else toast("尚未允许安装，可在系统设置中重新检查更新");
        });
    }
    private void install(){
        if(!allowed()){
            dialog=new AlertDialog.Builder(owner).setTitle("允许安装更新")
                .setMessage("安卓需要单独授权。请在下一页允许“观澜投研”安装应用，然后返回确认本次更新。")
                .setNegativeButton("取消",null).setPositiveButton("前往设置",(d,i)->{
                    try{
                        permissionPending=true;
                        owner.startActivityForResult(new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                            Uri.parse("package:"+owner.getPackageName())),INSTALL_PERMISSION);
                    }catch(RuntimeException e){permissionPending=false;unavailable();}
                }).show();
            return;
        }
        try{
            Uri file=UpdateProvider.uri(owner);
            Intent launch=new Intent(Intent.ACTION_VIEW).setDataAndType(file,UpdateProvider.MIME)
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
            launch.setClipData(ClipData.newRawUri("观澜投研",file));
            owner.startActivity(launch);
        }catch(RuntimeException e){unavailable();}
    }
    private void unavailable(){
        dialog=new AlertDialog.Builder(owner).setTitle("无法打开系统安装界面")
                .setMessage("请确认设备允许安装应用，也可以用浏览器下载官网安装包。")
                .setPositiveButton("官网下载",(d,i)->{
                    try{owner.startActivity(new Intent(Intent.ACTION_VIEW,Uri.parse(ready.url)));}
                    catch(RuntimeException e){toast("未找到可用浏览器");}
                }).setNegativeButton("取消",null).show();
    }
}
