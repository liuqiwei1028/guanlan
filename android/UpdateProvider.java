package cn.guanlan.research;

import android.content.*;
import android.database.*;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;
import java.io.*;

// Non-exported. Grant read access only to the verified APK for this installation.
public final class UpdateProvider extends ContentProvider {
    static final String MIME="application/vnd.android.package-archive";
    static File file(Context ctx){return new File(ctx.getCacheDir(),"verified-update.apk");}
    static Uri uri(Context ctx){
        return Uri.parse("content://"+ctx.getPackageName()+".updates/verified-update.apk");
    }
    private File checked(Uri requested){
        if(!uri(getContext()).equals(requested))throw new SecurityException("Unknown file");
        return file(getContext());
    }
    @Override public boolean onCreate(){return true;}
    @Override public String getType(Uri u){checked(u);return MIME;}
    @Override public ParcelFileDescriptor openFile(Uri u,String mode)throws FileNotFoundException{
        if(!"r".equals(mode))throw new SecurityException("Read only");
        return ParcelFileDescriptor.open(checked(u),ParcelFileDescriptor.MODE_READ_ONLY);
    }
    @Override public Cursor query(Uri u,String[] columns,String where,String[] args,String order){
        File f=checked(u);
        if(columns==null)columns=new String[]{OpenableColumns.DISPLAY_NAME,OpenableColumns.SIZE};
        MatrixCursor c=new MatrixCursor(columns);
        MatrixCursor.RowBuilder r=c.newRow();
        for(String col:columns){
            if(OpenableColumns.DISPLAY_NAME.equals(col))r.add("Guanlan.apk");
            else if(OpenableColumns.SIZE.equals(col))r.add(f.length());
            else r.add(null);
        }
        return c;
    }
    @Override public Uri insert(Uri u,ContentValues v){throw new UnsupportedOperationException();}
    @Override public int update(Uri u,ContentValues v,String w,String[] a){throw new UnsupportedOperationException();}
    @Override public int delete(Uri u,String w,String[] a){throw new UnsupportedOperationException();}
}
