package model;

import java.util.UUID;

public class Recon {
    private UUID id;
    private User user = new User();
    private Target target = new Target();
    private String ip_address, domain_names, tech_stacks;
    
    public Recon(User user, String ip_address, String domain_names, String tech_stacks) {
        this.id = UUID.randomUUID();
        this.user = user;
        this.ip_address = ip_address;
        this.domain_names = domain_names;
        this.tech_stacks = tech_stacks;
    }

    public UUID getId() {
        return id;
    }

    public User getUser() {
        return user;
    }

    public Target getTarget() {
        return target;
    }

    public String getIp_address() {
        return ip_address;
    }

    public String getDomain_names() {
        return domain_names;
    }

    public String getTech_stacks() {
        return tech_stacks;
    }

    public void setId(UUID id) {
        this.id = id;
    }

    public void setUser(User user) {
        this.user = user;
    }

    public void setTarget(Target target) {
        this.target = target;
    }

    public void setIp_address(String ip_address) {
        this.ip_address = ip_address;
    }

    public void setDomain_names(String domain_names) {
        this.domain_names = domain_names;
    }

    public void setTech_stacks(String tech_stacks) {
        this.tech_stacks = tech_stacks;
    }
    
    
}
