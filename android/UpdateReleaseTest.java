package cn.guanlan.research;

import java.io.*;
import java.security.*;
import java.util.*;

// Host-side regression checks. Compiled separately, never bundled in the APK.
public final class UpdateReleaseTest {
    private static final String PKG="cn.guanlan.research.preview";
    private static void check(boolean value){if(!value)throw new AssertionError();}
    private static void bad(UpdateRelease r,byte[] data,boolean cancelled,Class<?> problem)throws Exception{
        try{
            r.copyVerified(new ByteArrayInputStream(data),new ByteArrayOutputStream(),()->cancelled,p->{});
            throw new AssertionError("invalid file accepted");
        }catch(Exception ex){check(problem.isInstance(ex));}
    }
    public static void main(String[] args)throws Exception{
        String hash="ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad";
        UpdateRelease r=new UpdateRelease(PKG,PKG,23001,"2.3.1",3,hash,"");
        check(r.shouldPrompt(23000,false,0,0,500));
        check(!r.shouldPrompt(23001,true,0,0,500));
        check(!r.shouldPrompt(23002,true,0,0,500));
        check(!r.shouldPrompt(23000,false,23001,600,500));
        check(r.shouldPrompt(23000,true,23001,600,500));
        check(r.shouldPrompt(23000,false,23001,600,600));
        check(r.shouldPrompt(22000,false,23000,600,500));
        check(r.url.equals("https://www.boxtool.net/Guanlan-2.3.1.apk"));
        for(String name:new String[]{"../2.3.1","2.3.1?q=x","https://example.invalid","2.3"}){
            try{new UpdateRelease(PKG,PKG,1,name,3,hash,"");throw new AssertionError();}
            catch(IOException ok){}
        }
        try{new UpdateRelease(PKG,"other",2,"2.3.1",3,hash,"");throw new AssertionError();}
        catch(IOException ok){}
        ByteArrayOutputStream out=new ByteArrayOutputStream();
        ArrayList<Integer> values=new ArrayList<>();
        byte[] abc={97,98,99};
        r.copyVerified(new ByteArrayInputStream(abc),out,()->false,values::add);
        check(Arrays.equals(abc,out.toByteArray())&&values.get(values.size()-1)==100);
        bad(r,abc,true,InterruptedIOException.class);
        bad(r,new byte[]{97,98},false,IOException.class);
        bad(r,new byte[]{97,98,99,100},false,IOException.class);
        bad(r,new byte[]{97,98,98},false,GeneralSecurityException.class);
        if(args.length==5){
            File apk=new File(args[0]);
            UpdateRelease real=new UpdateRelease(PKG,PKG,Integer.parseInt(args[1]),args[2],
                    Long.parseLong(args[3]),args[4],"");
            try(InputStream in=new FileInputStream(apk)){
                real.copyVerified(in,new ByteArrayOutputStream(),()->false,values::add);
                check(real.url.endsWith("/"+apk.getName()));
            }
        }
        System.out.println("Versioning, snooze, validation, download, cancellation and integrity checks passed");
    }
}
