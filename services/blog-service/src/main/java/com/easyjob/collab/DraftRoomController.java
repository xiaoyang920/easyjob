package com.easyjob.collab;

import com.easyjob.exception.BusinessException;
import com.easyjob.utils.UserContext;
import com.easyjob.vo.ResponseVO;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.CacheControl;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

import java.util.Map;
import java.util.UUID;

@RestController
@RequestMapping("/api/collab")
@ConditionalOnProperty(name="easyjob.collab.enabled",havingValue="true")
public class DraftRoomController {
    private final DraftRooms rooms;
    private final DraftSocket socket;
    public DraftRoomController(DraftRooms rooms,DraftSocket socket){this.rooms=rooms;this.socket=socket;}
    public record Start(long articleId,long revisionId,long lockVersion){}
    public record Role(String role){}
    public record LinkAccess(Boolean enabled){}
    public record Invite(UUID token){}
    public record Finish(long version,String hash,Long settingsVersion){}
    private long actor(){
        Long uid=UserContext.getUserId();
        if(uid==null || uid<=0)throw new BusinessException(401,"请先登录");
        return uid;
    }
    @GetMapping("/access")
    public ResponseEntity<ResponseVO<Boolean>> access(@RequestParam(required=false) UUID session) {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore())
                .body(ResponseVO.success(rooms.eligible(actor(),session==null?null:session.toString())));
    }
    @GetMapping("/documents")
    public ResponseEntity<ResponseVO<DraftRooms.Documents>> documents(
            @RequestParam(defaultValue="all") String scope,
            @RequestParam(defaultValue="") String search,
            @RequestParam(defaultValue="1") int page) {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore())
                .body(ResponseVO.success(rooms.documents(actor(),scope,search,page)));
    }
    @PostMapping
    public ResponseVO<?> start(@RequestBody Start input) throws Exception {
        return ResponseVO.success(Map.of("session",rooms.start(actor(),input.articleId,input.revisionId,input.lockVersion)));
    }
    @GetMapping("/{id}/settings")
    public ResponseEntity<?> settings(@PathVariable UUID id) throws Exception {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore())
                .body(ResponseVO.success(rooms.settings(actor(),id.toString())));
    }
    @PutMapping("/{id}/settings")
    public ResponseVO<?> saveSettings(@PathVariable UUID id,@RequestBody com.easyjob.dto.ArticleCreateDTO input) throws Exception {
        return ResponseVO.success(Map.of("lockVersion",rooms.saveSettings(actor(),id.toString(),input)));
    }
    @GetMapping("/{id}/members")
    public ResponseVO<?> members(@PathVariable UUID id) {
        return ResponseVO.success(rooms.members(actor(),id.toString()));
    }
    @GetMapping("/{id}/sharing")
    public ResponseEntity<ResponseVO<DraftRooms.Sharing>> sharing(@PathVariable UUID id) {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore())
                .body(ResponseVO.success(rooms.sharing(actor(),id.toString())));
    }
    @PutMapping("/{id}/sharing")
    public ResponseEntity<ResponseVO<DraftRooms.Sharing>> sharing(@PathVariable UUID id,@RequestBody LinkAccess input) {
        if(input.enabled==null)throw new BusinessException(400,"请指定分享范围");
        var result=rooms.setSharing(actor(),id.toString(),input.enabled);
        socket.refresh(id.toString());
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(ResponseVO.success(result));
    }
    @PostMapping("/{id}/join")
    public ResponseVO<?> join(@PathVariable UUID id,@RequestBody Invite input) {
        rooms.join(actor(),id.toString(),input.token);
        return ResponseVO.success("已加入协作");
    }
    @PutMapping("/{id}/members/{member}")
    public ResponseVO<?> change(@PathVariable UUID id,@PathVariable long member,@RequestBody Role input) {
        long user=actor();
        rooms.change(user,id.toString(),member,input.role);
        socket.refresh(id.toString());
        return ResponseVO.success(rooms.members(user,id.toString()));
    }
    public record SaveVersion(long version,String hash,String title) {}

    @GetMapping("/{id}/comments")
    public ResponseEntity<?> comments(@PathVariable UUID id,
            @RequestParam(defaultValue="false") boolean anchorsOnly) throws Exception {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore())
                .body(ResponseVO.success(rooms.comments.list(id.toString(),actor(),anchorsOnly)));
    }

    @PostMapping("/{id}/comments")
    public ResponseVO<?> comment(@PathVariable UUID id,@RequestBody DraftComments.Post input) throws Exception {
        rooms.comments.post(id.toString(),actor(),input);
        socket.comments(id.toString(),true);
        return ResponseVO.success("已发表");
    }

    public record Resolution(Boolean resolved) {}
    @PutMapping("/{id}/comments/{thread}")
    public ResponseVO<?> resolve(@PathVariable UUID id,@PathVariable UUID thread,@RequestBody Resolution input) {
        if(input.resolved==null) throw new BusinessException(400,"请指定讨论状态");
        rooms.comments.resolve(id.toString(),actor(),thread,input.resolved);
        socket.comments(id.toString(),true);
        return ResponseVO.success("已更新讨论状态");
    }

    @GetMapping("/{id}/versions")
    public ResponseEntity<?> versions(@PathVariable UUID id,@RequestParam(required=false) Long before) {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore())
                .body(ResponseVO.success(rooms.versions(actor(),id.toString(),before)));
    }
    @GetMapping("/{id}/versions/{target}")
    public ResponseEntity<?> preview(@PathVariable UUID id,@PathVariable long target) {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore())
                .body(ResponseVO.success(Map.of("doc",rooms.preview(actor(),id.toString(),target))));
    }
    @PostMapping("/{id}/versions")
    public ResponseVO<?> save(@PathVariable UUID id,@RequestBody SaveVersion input) throws Exception {
        rooms.save(actor(),id.toString(),input.version,input.hash,input.title);
        return ResponseVO.success("已保存版本");
    }
    @PostMapping("/{id}/versions/{target}/restore")
    public ResponseVO<?> restore(@PathVariable UUID id,@PathVariable long target,@RequestBody Finish input) throws Exception {
        rooms.restore(actor(),id.toString(),target,input.version,input.hash);
        socket.refresh(id.toString());
        return ResponseVO.success("已恢复版本");
    }
    @PostMapping("/{id}/finish")
    public ResponseVO<?> finish(@PathVariable UUID id,@RequestBody Finish input) throws Exception {
        return close(id,input,false);
    }
    @PostMapping("/{id}/submit")
    public ResponseVO<?> submit(@PathVariable UUID id,@RequestBody Finish input) throws Exception {
        return close(id,input,true);
    }
    private ResponseVO<?> close(UUID id,Finish input,boolean submit) throws Exception {
        String article=rooms.finish(actor(),id.toString(),input.version,input.hash,submit,input.settingsVersion);
        return ResponseVO.success(Map.of("articleId",article));
    }
}
