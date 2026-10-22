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
}
