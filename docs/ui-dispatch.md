# 后台任务与 UI 线程

在窗口挂载或事件回调里取得 `auto ui = ryn::currentWindow().dispatcher();`，把这个可复制的句柄交给后台工作。工作线程只准备值，访问 Signal、Memo、Scope 和修改组件必须留在创建它们的线程。显式越界操作抛出 `std::logic_error`，Scope 仍须由 owner 线程析构。

## 状态和事件

- 日志、完成通知和命令用 `ui.post(callback)`。成功返回 `PostResult::Queued`，在 UI 线程投递也必须等下一次排队处理。已接收事件保持 FIFO。
- 高频快照在启动生产者之前创建一次 `auto readings = ui.latest();`，随后使用 `readings.post(revision, callback)`。每个流独立记录已接受的最大版本号。副本共享同一个流。未消费快照可替换，返回 `Coalesced`，旧版和重复版返回 `Stale`。重启生产者若重置版本，应创建新流并使旧目标失效。
- 满载返回 `Full`，本次消息没有被接收。应用决定暂停生产或重试，不能把失败计为已交付。窗口或目标失效返回 `Closed`。用 `ui.stats()` 查看等待、合并、过期、满载、取消和执行计数。
- 对已有异步校验、选项和确认接口传入 `ui.ownerPost()`，它在关闭时忽略迟到结果，满载时抛出 `std::overflow_error`。有背压要求的生产者应直接处理 `post` 的返回值。

## 生命周期

目标比窗口短时，在 UI 线程调用 `ui.scoped(scope)`。销毁 Scope 会使其所有派生句柄及未执行回调失效。闭包持有独立快照或弱引用，不跨线程捕获 UI 对象的裸指针。被合并或拒绝的任务可在生产线程释放。工作线程由应用停止并回收，不持有业务锁等待 UI。投递不会主动触发布局，实际状态变化通过现有脏队列请求帧。
