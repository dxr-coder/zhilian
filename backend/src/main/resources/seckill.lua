-- 秒杀资格 Lua（原子三步）：查号牌→查重复→扣号牌+记名单
-- 注意：XADD 是非确定性命令，Lua 内禁用——入队由 Java 在返回0后单独执行（黑马同构）
-- KEYS[1]=seckill:stock:{id}  KEYS[2]=seckill:buyer:{id}
-- ARGV[1]=buyer
local stock = tonumber(redis.call('GET', KEYS[1]))
if stock == nil or stock <= 0 then
    return 1
end
if redis.call('SISMEMBER', KEYS[2], ARGV[1]) == 1 then
    return 2
end
redis.call('DECR', KEYS[1])
redis.call('SADD', KEYS[2], ARGV[1])
return 0
