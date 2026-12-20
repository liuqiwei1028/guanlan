package cn.guanlan.research;

import java.io.*;
import java.net.*;
import java.security.*;
import java.util.Locale;
import java.util.function.*;

final class UpdateRelease {
    static final String ORIGIN="https://www.boxtool.net/";
    static final int MAX_APK=150*1024*1024;
    final int code;
    final long bytes;
    final String name, notes, sha256, url;

    UpdateRelease(String currentPackage,String targetPackage,int code,String name,long bytes,
                  String digest,String notes) throws IOException {
        if(!currentPackage.equals(targetPackage)||code<=0||!name.matches("[0-9]{1,5}\\.[0-9]{1,5}\\.[0-9]{1,5}")
                ||bytes<=0||bytes>MAX_APK||!digest.matches("[0-9a-f]{64}")||notes.length()>1200)
            throw new IOException("invalid release");
        this.code=code;
        this.name=name;
        this.bytes=bytes;
        this.notes=notes;
        this.sha256=digest;
        url=ORIGIN+"Guanlan-"+name+(currentPackage.endsWith(".preview")?"":"-release")+".apk";
    }

    boolean shouldPrompt(long installed,boolean manual,int laterCode,long laterUntil,long now){
        return code>installed && (manual||laterCode!=code||now>=laterUntil);
    }

    static HttpURLConnection open(String url) throws IOException {
        HttpURLConnection c=(HttpURLConnection)new URL(url).openConnection();
        c.setInstanceFollowRedirects(false);
        c.setConnectTimeout(10000);
        c.setReadTimeout(20000);
        c.setUseCaches(false);
        c.setRequestProperty("Accept-Encoding","identity");
        c.setRequestProperty("Cache-Control","no-cache");
        try{
            if(c.getResponseCode()!=200)throw new IOException("unexpected HTTP status");
            return c;
        }catch(IOException e){c.disconnect();throw e;}
    }

    // Only promote a complete, verified download. Never install a partial file.
    void copyVerified(InputStream input,OutputStream output,BooleanSupplier cancel,IntConsumer progress)
            throws IOException,GeneralSecurityException {
        MessageDigest digest=MessageDigest.getInstance("SHA-256");
        byte[] buf=new byte[65536];
        long total=0;
        int count,last=-1;
        while((count=input.read(buf))!=-1){
            if(cancel.getAsBoolean())throw new InterruptedIOException();
            total+=count;
            if(total>bytes)throw new IOException("APK too large");
            digest.update(buf,0,count);
            output.write(buf,0,count);
            int percent=(int)(total*100/bytes);
            if(percent!=last){last=percent;progress.accept(percent);}
        }
        if(total!=bytes)throw new IOException("incomplete download");
        StringBuilder hex=new StringBuilder();
        for(byte b:digest.digest())hex.append(String.format(Locale.ROOT,"%02x",b&255));
        if(!sha256.equals(hex.toString()))throw new GeneralSecurityException("APK digest mismatch");
    }
}
