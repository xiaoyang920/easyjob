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
    public record Finish(long version,String hash){}
    private long actor(){
        Long uid=UserContext.getUserId();
        if(uid==null || uid<=0)throw new BusinessException(401,"请先登录");
        return uid;
    }
    @PostMapping
    public ResponseVO<?> start(@RequestBody Start input) throws Exception {
        return ResponseVO.success(Map.of("session",rooms.start(actor(),input.articleId,input.revisionId,input.lockVersion)));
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
    @PostMapping("/{id}/finish")
    public ResponseVO<?> finish(@PathVariable UUID id,@RequestBody Finish input) throws Exception {
        String article=rooms.finish(actor(),id.toString(),input.version,input.hash);
        socket.refresh(id.toString());
        return ResponseVO.success(Map.of("articleId",article));
    }
}
